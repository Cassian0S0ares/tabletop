from datetime import timedelta

import pytest
from django.core.exceptions import PermissionDenied
from django.urls import reverse
from django.utils import timezone

from apps.tables import services
from apps.tables.models import Invite, Table, TableMember
from tests.conftest import make_user

pytestmark = pytest.mark.django_db


# --- Criação e vínculo -----------------------------------------------------------------------


def test_create_table_makes_creator_the_dm(dm_user):
    table = services.create_table(dm_user, "  Minha   mesa ")
    member = services.get_active_member(dm_user, table.pk)
    assert member.is_dm and member.is_active
    assert table.owner == dm_user and table.max_players == 6


def test_only_one_dm_per_table(table, player_user):
    with pytest.raises(Exception):  # noqa: B017 - violação da restrição única parcial
        TableMember.objects.create(table=table, user=player_user, role=TableMember.Role.DM)


def test_non_member_has_no_active_membership(table, outsider):
    assert services.get_active_member(outsider, table.pk) is None


# --- Convites --------------------------------------------------------------------------------


def test_invite_code_format(invite):
    assert len(invite.code) == 8
    assert not set(invite.code) & set("01OIL")
    assert invite.expires_at > timezone.now() + timedelta(days=6)


def test_creating_new_invite_revokes_previous(dm_member):
    first = services.create_invite(dm_member)
    second = services.create_invite(dm_member)
    first.refresh_from_db()
    assert first.revoked_at is not None
    assert services.active_invite(dm_member.table) == second


def test_player_cannot_create_or_revoke_invite(player_member):
    with pytest.raises(PermissionDenied):
        services.create_invite(player_member)
    with pytest.raises(PermissionDenied):
        services.revoke_invite(player_member)


def test_join_creates_player_membership(invite, player_user):
    member, created = services.join_with_code(player_user, invite.code.lower())
    assert created and member.role == TableMember.Role.PLAYER
    invite.refresh_from_db()
    assert invite.uses == 1


def test_join_twice_does_not_duplicate_or_consume_invite(invite, player_user):
    services.join_with_code(player_user, invite.code)
    member, created = services.join_with_code(player_user, invite.code)
    assert not created
    assert TableMember.objects.filter(user=player_user).count() == 1
    invite.refresh_from_db()
    assert invite.uses == 1


@pytest.mark.parametrize(
    ("mutate", "expected"),
    [
        (lambda i: setattr(i, "revoked_at", timezone.now()), "revoked"),
        (lambda i: setattr(i, "expires_at", timezone.now() - timedelta(seconds=1)), "expired"),
        (lambda i: (setattr(i, "max_uses", 1), setattr(i, "uses", 1)), "exhausted"),
    ],
)
def test_join_rejects_unusable_invites(invite, player_user, mutate, expected):
    mutate(invite)
    invite.save()
    with pytest.raises(services.JoinError) as exc:
        services.join_with_code(player_user, invite.code)
    assert exc.value.code == expected


def test_join_with_unknown_code(player_user, db):
    with pytest.raises(services.JoinError) as exc:
        services.join_with_code(player_user, "ZZZZZZZZ")
    assert exc.value.code == "invalid"


def test_table_is_full_after_six_players(table, invite):
    for i in range(6):
        services.join_with_code(make_user(f"p{i}@example.com"), invite.code)
    assert services.active_player_count(table) == 6
    with pytest.raises(services.JoinError) as exc:
        services.join_with_code(make_user("p7@example.com"), invite.code)
    assert exc.value.code == "full"


def test_leaving_frees_a_seat(table, invite):
    members = [
        services.join_with_code(make_user(f"p{i}@example.com"), invite.code)[0] for i in range(6)
    ]
    services.leave_table(members[0])
    member, created = services.join_with_code(make_user("novo@example.com"), invite.code)
    assert created


def test_removed_user_can_return_with_valid_invite(dm_member, invite, player_user):
    member, _ = services.join_with_code(player_user, invite.code)
    services.remove_member(dm_member, member.pk)
    assert services.get_active_member(player_user, dm_member.table_id) is None
    again, created = services.join_with_code(player_user, invite.code)
    assert created and again.pk == member.pk and again.is_active


def test_banned_user_cannot_return_until_unbanned(dm_member, invite, player_user):
    member, _ = services.join_with_code(player_user, invite.code)
    services.ban_member(dm_member, member.pk)
    with pytest.raises(services.JoinError) as exc:
        services.join_with_code(player_user, invite.code)
    assert exc.value.code == "banned"
    services.unban_member(dm_member, member.pk)
    again, _ = services.join_with_code(player_user, invite.code)
    assert again.is_active


# --- Permissões nos serviços -----------------------------------------------------------------


def test_player_cannot_remove_ban_rename_or_delete(player_member, dm_member):
    with pytest.raises(PermissionDenied):
        services.remove_member(player_member, dm_member.pk)
    with pytest.raises(PermissionDenied):
        services.ban_member(player_member, dm_member.pk)
    with pytest.raises(PermissionDenied):
        services.rename_table(player_member, "Outro nome")
    with pytest.raises(PermissionDenied):
        services.delete_table(player_member, player_member.table.name)


def test_dm_cannot_remove_or_ban_self(dm_member):
    with pytest.raises(PermissionDenied):
        services.remove_member(dm_member, dm_member.pk)
    with pytest.raises(PermissionDenied):
        services.ban_member(dm_member, dm_member.pk)


def test_dm_cannot_leave(dm_member):
    with pytest.raises(PermissionDenied):
        services.leave_table(dm_member)


def test_cannot_act_on_member_of_another_table(dm_member, outsider):
    other = services.create_table(outsider, "Outra mesa")
    other_dm = services.get_active_member(outsider, other.pk)
    with pytest.raises(TableMember.DoesNotExist):
        services.remove_member(dm_member, other_dm.pk)


def test_delete_requires_exact_name(dm_member):
    with pytest.raises(ValueError):
        services.delete_table(dm_member, "nome errado")
    assert Table.objects.filter(pk=dm_member.table_id).exists()
    services.delete_table(dm_member, "Mina Perdida")
    assert not Table.objects.filter(pk=dm_member.table_id).exists()


# --- Views (HTTP): matriz de permissões ------------------------------------------------------


def _dm_post_urls(table, target_member):
    t, m = table.pk, target_member.pk
    return [
        reverse("tables:rename", args=[t]),
        reverse("tables:invite-create", args=[t]),
        reverse("tables:invite-revoke", args=[t]),
        reverse("tables:member-remove", args=[t, m]),
        reverse("tables:member-ban", args=[t, m]),
        reverse("tables:member-unban", args=[t, m]),
    ]


def test_dm_endpoints_for_anonymous_redirect_to_login(client, table, player_member):
    for url in _dm_post_urls(table, player_member):
        resp = client.post(url, {"name": "xxx"})
        assert resp.status_code == 302 and "/contas/entrar/" in resp.url, url


def test_dm_endpoints_are_404_for_non_members(client, login, outsider, table, player_member):
    login(outsider)
    for url in _dm_post_urls(table, player_member):
        assert client.post(url, {"name": "xxx"}).status_code == 404, url
    assert client.get(reverse("tables:detail", args=[table.pk])).status_code == 404


def test_dm_endpoints_are_403_for_players(client, login, player_user, table, player_member):
    login(player_user)
    for url in _dm_post_urls(table, player_member):
        assert client.post(url, {"name": "xxx"}).status_code == 403, url
    assert client.get(reverse("tables:delete", args=[table.pk])).status_code == 403
    table.refresh_from_db()
    assert table.name == "Mina Perdida"
    player_member.refresh_from_db()
    assert player_member.is_active


def test_dm_endpoints_reject_get(client, login, dm_user, table, player_member):
    login(dm_user)
    for url in _dm_post_urls(table, player_member):
        assert client.get(url).status_code == 405, url


def test_dm_can_manage_via_http(client, login, dm_user, table, player_member):
    login(dm_user)
    client.post(reverse("tables:rename", args=[table.pk]), {"name": "Nova Mina"})
    table.refresh_from_db()
    assert table.name == "Nova Mina"
    client.post(reverse("tables:member-ban", args=[table.pk, player_member.pk]))
    player_member.refresh_from_db()
    assert player_member.status == TableMember.Status.BANNED


def test_dm_cannot_target_member_from_other_table_via_http(client, login, dm_user, table, outsider):
    other = services.create_table(outsider, "Outra")
    other_player_user = make_user("op@example.com")
    inv = services.create_invite(services.get_active_member(outsider, other.pk))
    other_member, _ = services.join_with_code(other_player_user, inv.code)
    login(dm_user)
    resp = client.post(reverse("tables:member-remove", args=[table.pk, other_member.pk]))
    assert resp.status_code == 404
    other_member.refresh_from_db()
    assert other_member.is_active


def test_table_list_shows_only_own_tables(client, login, dm_user, outsider, table):
    services.create_table(outsider, "Mesa Secreta")
    login(dm_user)
    html = client.get(reverse("tables:list")).content.decode()
    assert "Mina Perdida" in html and "Mesa Secreta" not in html


def test_join_flow_via_link(client, login, player_user, table, invite):
    login(player_user)
    url = reverse("tables:join", args=[invite.code])
    assert client.get(url).status_code == 200  # tela de confirmação
    resp = client.post(url)
    assert resp.status_code == 302 and resp.url == reverse("tables:detail", args=[table.pk])
    assert services.get_active_member(player_user, table.pk) is not None


def test_join_by_typed_code(client, login, player_user, invite):
    login(player_user)
    resp = client.post(
        reverse("tables:join-code"), {"code": f" {invite.code[:4].lower()} {invite.code[4:]} "}
    )
    assert resp.status_code == 302 and resp.url == reverse("tables:join", args=[invite.code])


def test_join_with_revoked_invite_shows_error(client, login, player_user, dm_member, invite):
    services.revoke_invite(dm_member)
    login(player_user)
    resp = client.post(reverse("tables:join", args=[invite.code]), follow=True)
    assert "revogado" in resp.content.decode()
    assert services.get_active_member(player_user, dm_member.table_id) is None


def test_existing_member_following_link_goes_to_table(
    client, login, player_member, player_user, invite
):
    login(player_user)
    resp = client.get(reverse("tables:join", args=[invite.code]))
    assert resp.status_code == 302 and resp.url == reverse("tables:detail", args=[invite.table_id])


def test_player_view_hides_dm_controls(client, login, player_user, player_member, table):
    login(player_user)
    html = client.get(reverse("tables:detail", args=[table.pk])).content.decode()
    assert "Encerrar mesa" not in html and "Gerar convite" not in html and "Sair da mesa" in html


def test_leave_via_http(client, login, player_user, player_member, table):
    login(player_user)
    resp = client.post(reverse("tables:leave", args=[table.pk]))
    assert resp.status_code == 302
    assert services.get_active_member(player_user, table.pk) is None


def test_invite_model_usability():
    now = timezone.now()
    assert Invite(expires_at=now + timedelta(days=1)).is_usable()
    assert not Invite(expires_at=now - timedelta(days=1)).is_usable()
    assert not Invite(max_uses=2, uses=2).is_usable()


def test_invite_options_validity_and_uses(client, dm_user, table):
    from apps.tables.models import Invite

    client.force_login(dm_user)
    url = reverse("tables:invite-create", args=[table.pk])
    client.post(url, {"validity_days": "0", "max_uses": "3"})
    invite = Invite.objects.filter(table=table, revoked_at__isnull=True).get()
    assert invite.expires_at is None and invite.max_uses == 3
    client.post(url, {"validity_days": "999", "max_uses": "abc"})  # inválidos: padrão
    invite = Invite.objects.filter(table=table, revoked_at__isnull=True).get()
    assert invite.max_uses is None
    assert invite.expires_at > timezone.now() + timedelta(days=6)
