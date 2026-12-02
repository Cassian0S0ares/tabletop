import json

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse

from apps.board.models import Map, MapItem
from apps.tables import services as table_services
from tests.conftest import png_bytes

pytestmark = pytest.mark.django_db


def post(client, name, *args, data=None, method="post"):
    url = reverse(name, args=args)
    return getattr(client, method)(
        url, data=json.dumps(data or {}), content_type="application/json"
    )


@pytest.fixture
def ids(table, mk_item, player_member):
    token = mk_item(controller_ids=[player_member.pk])
    other = mk_item(name="Orc", x=6, y=6)
    active = Map.objects.get(table=table, is_active=True)
    return {"table": table.pk, "token": token.pk, "other": other.pk, "map": active.pk}


def test_unauthenticated_gets_401_json(client, table):
    resp = client.get(reverse("board:api-state", args=[table.pk]))
    assert resp.status_code == 401 and resp.json()["error"]["code"] == "unauthenticated"


def test_non_member_gets_404_on_every_endpoint(client, login, outsider, ids):
    login(outsider)
    t = ids["table"]
    calls = [
        client.get(reverse("board:api-state", args=[t])),
        post(client, "board:api-item-create", t, data={"kind": "token", "name": "x"}),
        post(
            client, "board:api-item-move", t, ids["token"], data={"x": 1, "y": 1, "base_version": 1}
        ),
        post(client, "board:api-item-detail", t, ids["token"], data={}, method="delete"),
        post(client, "board:api-map-create", t, data={"name": "x"}),
        post(client, "board:api-map-activate", t, ids["map"]),
        client.post(
            reverse("board:api-asset-upload", args=[t]),
            {"file": SimpleUploadedFile("a.png", png_bytes(), "image/png")},
        ),
    ]
    assert [r.status_code for r in calls] == [404] * len(calls)
    assert MapItem.objects.filter(pk=ids["token"]).exists()


def test_player_gets_403_on_dm_only_endpoints(client, login, player_user, ids):
    login(player_user)
    t = ids["table"]
    calls = {
        "item create": post(client, "board:api-item-create", t, data={"kind": "token", "name": "x"}),
        "item update": post(
            client, "board:api-item-detail", t, ids["token"],
            data={"base_version": 1, "changes": {"name": "hack"}}, method="patch",
        ),
        "item delete": post(client, "board:api-item-detail", t, ids["token"], method="delete"),
        "map create": post(client, "board:api-map-create", t, data={"name": "x"}),
        "map update": post(client, "board:api-map-detail", t, ids["map"], data={"name": "x"}, method="patch"),
        "map delete": post(client, "board:api-map-detail", t, ids["map"], method="delete"),
        "map activate": post(client, "board:api-map-activate", t, ids["map"]),
    }  # fmt: skip
    assert {k: r.status_code for k, r in calls.items()} == {k: 403 for k in calls}
    assert MapItem.objects.get(pk=ids["token"]).name == "Goblin"


def test_player_moves_own_token_via_api(client, login, player_user, ids):
    login(player_user)
    resp = post(
        client,
        "board:api-item-move",
        ids["table"],
        ids["token"],
        data={"x": 7, "y": 4, "base_version": 1},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["item"]["x"] == 7 and body["item"]["version"] == 2 and body["seq"] >= 1


def test_player_can_move_foreign_token_via_api_unless_locked(client, login, player_user, ids):
    login(player_user)
    resp = post(
        client,
        "board:api-item-move",
        ids["table"],
        ids["other"],
        data={"x": 1, "y": 1, "base_version": 1},
    )
    assert resp.status_code == 200 and MapItem.objects.get(pk=ids["other"]).x == 1
    MapItem.objects.filter(pk=ids["other"]).update(locked=True)
    resp = post(
        client,
        "board:api-item-move",
        ids["table"],
        ids["other"],
        data={"x": 2, "y": 2, "base_version": 2},
    )
    assert resp.status_code == 403 and resp.json()["error"]["code"] == "forbidden"


def test_stale_move_returns_409_with_current_item(client, login, dm_user, player_user, ids):
    login(dm_user)
    post(
        client,
        "board:api-item-move",
        ids["table"],
        ids["token"],
        data={"x": 9, "y": 9, "base_version": 1},
    )
    login(player_user)
    resp = post(
        client,
        "board:api-item-move",
        ids["table"],
        ids["token"],
        data={"x": 1, "y": 1, "base_version": 1},
    )
    assert resp.status_code == 409
    assert resp.json()["error"]["detail"]["current"]["x"] == 9


def test_hidden_item_is_404_for_player_but_visible_to_dm(client, login, dm_user, player_user, ids):
    login(dm_user)
    post(
        client, "board:api-item-detail", ids["table"], ids["other"],
        data={"base_version": 1, "changes": {"visible_to_players": False}}, method="patch",
    )  # fmt: skip
    state = client.get(reverse("board:api-state", args=[ids["table"]])).json()
    assert str(ids["other"]) in {i["id"] for i in state["items"]}
    login(player_user)
    state = client.get(reverse("board:api-state", args=[ids["table"]])).json()
    assert str(ids["other"]) not in {i["id"] for i in state["items"]}
    assert str(ids["other"]) not in json.dumps(state)


@pytest.mark.parametrize("raw", [b"{nao e json", b"[1, 2]", b"x" * 20000])
def test_malformed_bodies_are_400_or_413(client, login, dm_user, ids, raw):
    login(dm_user)
    resp = client.post(
        reverse("board:api-item-move", args=[ids["table"], ids["token"]]),
        data=raw,
        content_type="application/json",
    )
    assert resp.status_code in (400, 413)
    assert resp.json()["error"]["code"] == "invalid_message"


def test_wrong_method_is_405(client, login, dm_user, ids):
    login(dm_user)
    assert (
        client.get(reverse("board:api-item-move", args=[ids["table"], ids["token"]])).status_code
        == 405
    )


def test_dm_full_flow_via_api(client, login, dm_user, table):
    login(dm_user)
    t = table.pk
    upload = client.post(
        reverse("board:api-asset-upload", args=[t]),
        {"file": SimpleUploadedFile("a.png", png_bytes(), "image/png")},
    )
    assert upload.status_code == 200
    asset_id = upload.json()["asset"]["id"]

    created = post(
        client, "board:api-item-create", t,
        data={"kind": "token", "name": "Mago", "x": 3, "y": 3, "asset_id": asset_id},
    )  # fmt: skip
    assert created.status_code == 200
    item = created.json()["item"]
    assert item["asset_url"].startswith("/midia/")

    new_map = post(
        client, "board:api-map-create", t, data={"name": "Cripta", "cols": 10, "rows": 10}
    )
    map_id = new_map.json()["map"]["id"]
    activated = post(client, "board:api-map-activate", t, map_id)
    assert activated.status_code == 200
    assert (
        activated.json()["state"]["map"]["name"] == "Cripta"
        and activated.json()["state"]["items"] == []
    )

    deleted = post(client, "board:api-asset-delete", t, asset_id, method="delete")
    assert deleted.status_code == 409  # ainda usada pelo token do mapa anterior


def test_board_page_requires_membership(client, login, outsider, player_user, player_member, table):
    url = reverse("board:page", args=[table.pk])
    login(outsider)
    assert client.get(url).status_code == 404
    login(player_user)
    assert client.get(url).status_code == 200


def test_member_removed_loses_api_access(
    client, login, dm_member, player_member, player_user, table
):
    table_services.remove_member(dm_member, player_member.pk)
    login(player_user)
    assert client.get(reverse("board:api-state", args=[table.pk])).status_code == 404


# --- Página do tabuleiro -------------------------------------------------------------------------


def test_board_page_embeds_role_specific_snapshot(
    client, login, dm_user, player_user, player_member, table, mk_item
):
    from django.urls import reverse

    mk_item(name="Emboscada Secreta", visible_to_players=False)
    mk_item(name="Goblin Visivel", x=4, y=4)
    url = reverse("board:page", args=[table.pk])

    login(player_user)
    html = client.get(url).content.decode()
    assert "snapshot-data" in html and "Goblin Visivel" in html
    assert "Emboscada Secreta" not in html  # item oculto nunca chega ao navegador do jogador

    login(dm_user)
    html = client.get(url).content.decode()
    assert "Emboscada Secreta" in html and "Goblin Visivel" in html


def test_board_page_escapes_names_in_embedded_json(client, login, dm_user, table, mk_item):
    from django.urls import reverse

    mk_item(name="</script><script>alert(1)</script>")
    login(dm_user)
    html = client.get(reverse("board:page", args=[table.pk])).content.decode()
    assert "</script><script>alert(1)" not in html  # json_script escapa "<", ">" e "&"


def test_static_modules_exist():
    from django.contrib.staticfiles import finders

    for name in ("main", "api", "dom", "input", "panel", "render", "state"):
        assert finders.find(f"js/board/{name}.js"), name
    assert finders.find("css/board.css")
