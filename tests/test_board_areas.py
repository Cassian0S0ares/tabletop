"""Áreas de efeito (Fase 4): geometria G1–G8 (§3.7.9) e regras do serviço (RF-060–068)."""

import math
from datetime import timedelta

import pytest
from django.utils import timezone

from apps.board.geometry import Shape, covered_squares, token_hit
from apps.board.models import AreaEffect
from apps.board.services import areas, items, maps
from apps.board.services.errors import BoardError
from apps.board.services.snapshot import build_snapshot
from apps.tables import services as table_services
from tests.conftest import make_user

COLS = ROWS = 40  # "um mapa grande o bastante"


# --- Geometria (§3.7.9) --------------------------------------------------------------------------


def test_g1_sphere_radius_4_from_vertex_covers_52_squares():
    covered = covered_squares(Shape("sphere", 10, 10, size=4), COLS, ROWS)
    assert len(covered) == 52
    for qx, qy in [(1, 1), (-1, 1), (1, -1), (-1, -1)]:  # 13 por quadrante
        quadrant = {
            (c, r) for c, r in covered if (c + 0.5 - 10) * qx > 0 and (r + 0.5 - 10) * qy > 0
        }
        assert len(quadrant) == 13
    # Só (3,5; 3,5), (2,5; 3,5) e (3,5; 2,5) ficam fora em cada quadrante
    assert (13, 13) not in covered and (12, 13) not in covered and (13, 12) not in covered
    assert (11, 13) in covered and (13, 11) in covered


def test_g2_sphere_from_square_center_is_symmetric():
    covered = covered_squares(Shape("sphere", 10.5, 10.5, size=4), COLS, ROWS)
    assert (10, 10) in covered
    for c, r in covered:
        dc, dr = c - 10, r - 10
        for mc, mr in [(dc, -dr), (-dc, dr), (-dc, -dr), (dr, dc)]:
            assert (10 + mc, 10 + mr) in covered


def test_g3_cone_length_3_east_covers_4_squares():
    covered = covered_squares(Shape("cone", 5, 5, 0, size=3), COLS, ROWS)
    assert covered == {(6, 4), (6, 5), (7, 4), (7, 5)}  # colunas 5, 6, 7 com 0, 2 e 2


def test_g4_line_20_by_1_covers_one_row():
    covered = covered_squares(Shape("line", 0, 5.5, 0, size=20, width=1), COLS, ROWS)
    assert covered == {(c, 5) for c in range(20)}


def test_g5_cube_side_3_from_face_middle():
    covered = covered_squares(Shape("cube", 5, 6.5, 0, size=3), COLS, ROWS)
    assert covered == {(c, r) for c in range(5, 8) for r in range(5, 8)}


def test_g6_large_token_with_one_square_inside_is_hit():
    # Esfera de raio 1 na origem (0,0): só o centro (0,5; 0,5) do quadrado (0,0) fica dentro.
    sphere = Shape("sphere", 0, 0, size=1)
    assert token_hit(sphere, 0, 0, 2) is True  # Grande 2×2 cobrindo (0,0)–(1,1)
    assert token_hit(sphere, 1, 1, 2) is False


def test_g7_area_partly_outside_is_allowed_but_origin_outside_is_refused(dm_member):
    area, _ = areas.create_area(
        dm_member, {"shape": "sphere", "origin": {"x": 0, "y": 0}, "size": 4}
    )
    assert area.pk  # parte da esfera fica fora do mapa: as partes fora são ignoradas
    with pytest.raises(BoardError) as exc:
        areas.create_area(dm_member, {"shape": "sphere", "origin": {"x": -1, "y": 3}, "size": 2})
    assert exc.value.code == "out_of_bounds"


def test_g8_cone_at_45_degrees_is_the_0_degree_cone_rotated():
    east = Shape("cone", 10, 10, 0, size=6)
    diagonal = Shape("cone", 10, 10, 45, size=6)
    rad = math.radians(-45)
    for c in range(COLS):
        for r in range(ROWS):
            px, py = c + 0.5, r + 0.5
            dx, dy = px - 10, py - 10
            rx = 10 + dx * math.cos(rad) - dy * math.sin(rad)  # gira o ponto -45° na origem
            ry = 10 + dx * math.sin(rad) + dy * math.cos(rad)
            assert diagonal.contains(px, py) == east.contains(rx, ry)
    # 45° no sentido horário com y para baixo = sudeste
    assert diagonal.contains(13, 13) and not diagonal.contains(13, 7)


# --- Serviço --------------------------------------------------------------------------------------


@pytest.fixture
def big_map(dm_member):
    new_map, _ = maps.create_map(dm_member, "Grande", 40, 40)
    maps.activate_map(dm_member, new_map.pk)
    return new_map


@pytest.fixture
def my_token(dm_member, player_member, big_map, mk_item):
    token = mk_item(name="Mago", x=10, y=10, controller_ids=[str(player_member.pk)])
    return token


def fireball(**kw):
    data = {"shape": "sphere", "origin": {"x": 10, "y": 10}, "size": 4, "label": "Bola de Fogo"}
    data.update(kw)
    return data


def test_create_computes_affected_tokens(dm_member, big_map, mk_item):
    inside = mk_item(name="Perto", x=9, y=9)
    big = mk_item(
        name="Ogro", x=13, y=13, w=2, h=2
    )  # quadrado (13,13) fica fora, os outros 3 também
    mk_item(name="Longe", x=30, y=30)
    area, seq = areas.create_area(dm_member, fireball())
    assert area.status == "preview" and area.version == 1 and seq > 0
    assert area.affected_token_ids == [str(inside.pk)]
    assert str(big.pk) not in area.affected_token_ids


@pytest.mark.parametrize(
    "change, code",
    [
        ({"size": 0}, "invalid_size"),
        ({"size": 61}, "invalid_size"),
        ({"size": 2.5}, "invalid_size"),
        ({"shape": "hexagon"}, "invalid_value"),
        ({"origin": {"x": 10.25, "y": 10}}, "invalid_value"),
        ({"color": "#123456"}, "invalid_value"),
        ({"label": "x" * 41}, "invalid_value"),
    ],
)
def test_invalid_parameters_are_refused(dm_member, big_map, change, code):
    with pytest.raises(BoardError) as exc:
        areas.create_area(dm_member, fireball(**change))
    assert exc.value.code == code


def test_player_needs_own_token_as_caster(dm_member, player_member, big_map, my_token, mk_item):
    with pytest.raises(BoardError) as exc:
        areas.create_area(player_member, fireball())
    assert exc.value.code == "forbidden"
    other = mk_item(name="Do mestre", x=1, y=1)
    with pytest.raises(BoardError) as exc:
        areas.create_area(player_member, fireball(caster_token_id=str(other.pk)))
    assert exc.value.code == "forbidden"
    area, _ = areas.create_area(player_member, fireball(caster_token_id=str(my_token.pk)))
    assert area.caster_token_id == my_token.pk and area.created_by == player_member


def test_player_limits_one_preview_and_two_areas(dm_member, player_member, big_map, my_token):
    caster = {"caster_token_id": str(my_token.pk)}
    first, _ = areas.create_area(player_member, fireball(**caster))
    with pytest.raises(BoardError) as exc:
        areas.create_area(player_member, fireball(**caster))
    assert exc.value.code == "limit_reached"
    areas.confirm_area(player_member, first.pk, 120)
    second, _ = areas.create_area(player_member, fireball(**caster))
    areas.confirm_area(player_member, second.pk, None)
    with pytest.raises(BoardError) as exc:
        areas.create_area(player_member, fireball(**caster))
    assert exc.value.code == "limit_reached"


def test_map_limit_of_20(dm_member, big_map):
    for _ in range(areas.MAX_AREAS_PER_MAP):
        areas.create_area(dm_member, fireball())
    with pytest.raises(BoardError) as exc:
        areas.create_area(dm_member, fireball())
    assert exc.value.code == "limit_reached"


def test_confirm_freezes_affected_and_recalculate_updates(dm_member, big_map, mk_item):
    token = mk_item(name="Alvo", x=9, y=9)
    area, _ = areas.create_area(dm_member, fireball())
    area, _ = areas.confirm_area(dm_member, area.pk, 120)
    assert area.status == "active"
    assert timedelta(seconds=115) < area.expires_at - timezone.now() <= timedelta(seconds=120)
    items.move_item(dm_member, token.pk, 30, 30, token.version)
    area.refresh_from_db()
    assert area.affected_token_ids == [str(token.pk)]  # congelada (RF-062)
    area, _ = areas.recalculate_area(dm_member, area.pk)
    assert area.affected_token_ids == []


def test_confirm_until_removed_has_no_expiry(dm_member, big_map):
    area, _ = areas.create_area(dm_member, fireball())
    area, _ = areas.confirm_area(dm_member, area.pk, None)
    assert area.expires_at is None
    with pytest.raises(BoardError):
        areas.confirm_area(dm_member, area.pk, 120)  # já confirmada
    other, _ = areas.create_area(dm_member, fireball())
    with pytest.raises(BoardError) as exc:
        areas.confirm_area(dm_member, other.pk, 45)
    assert exc.value.code == "invalid_value"


def test_moving_active_area_recalculates(dm_member, big_map, mk_item):
    token = mk_item(name="Alvo", x=30, y=30)
    area, _ = areas.create_area(dm_member, fireball())
    area, _ = areas.confirm_area(dm_member, area.pk, 600)
    area, _ = areas.update_area(dm_member, area.pk, area.version, {"origin": {"x": 31, "y": 31}})
    assert area.affected_token_ids == [str(token.pk)]
    with pytest.raises(BoardError) as exc:
        areas.update_area(dm_member, area.pk, 1, {"size": 2})
    assert exc.value.code == "stale_version"


def test_only_creator_or_dm_edits(dm_member, player_member, big_map, my_token, invite):
    ana = make_user("ana@example.com", "Ana")
    ana_member, _ = table_services.join_with_code(ana, invite.code)
    area, _ = areas.create_area(player_member, fireball(caster_token_id=str(my_token.pk)))
    for action in (
        lambda: areas.remove_area(ana_member, area.pk),
        lambda: areas.confirm_area(ana_member, area.pk, 30),
        lambda: areas.recalculate_area(ana_member, area.pk),
    ):
        with pytest.raises(BoardError) as exc:
            action()
        assert exc.value.code == "forbidden"
    areas.remove_area(dm_member, area.pk)  # o mestre pode
    assert not AreaEffect.objects.exists()


def test_hidden_tokens_count_but_are_not_sent_to_players(
    dm_member, player_member, big_map, mk_item
):
    hidden = mk_item(name="Espião", x=10, y=10, visible_to_players=False)
    seen = mk_item(name="Guarda", x=9, y=9)
    area, _ = areas.create_area(dm_member, fireball())
    assert set(area.affected_token_ids) == {str(hidden.pk), str(seen.pk)}
    assert areas.serialize_area(area, player_member)["affected_token_ids"] == [str(seen.pk)]
    assert len(areas.serialize_area(area, dm_member)["affected_token_ids"]) == 2


def test_cylinder_height_is_informative(dm_member, big_map, mk_item):
    mk_item(name="Alvo", x=10, y=10)
    low, _ = areas.create_area(dm_member, fireball(shape="cylinder", size=2, height=1))
    high, _ = areas.create_area(dm_member, fireball(shape="cylinder", size=2, height=8))
    assert low.affected_token_ids == high.affected_token_ids  # RF-067
    assert (low.height, high.height) == (1, 8)
    sphere, _ = areas.create_area(dm_member, fireball(height=5))
    assert sphere.height is None


def test_expiry_and_abandoned_previews_are_swept(dm_member, big_map):
    active, _ = areas.create_area(dm_member, fireball())
    areas.confirm_area(dm_member, active.pk, 30)
    preview, _ = areas.create_area(dm_member, fireball())
    keeper, _ = areas.create_area(dm_member, fireball())
    AreaEffect.objects.filter(pk=active.pk).update(expires_at=timezone.now() - timedelta(seconds=1))
    AreaEffect.objects.filter(pk=preview.pk).update(
        updated_at=timezone.now() - timedelta(seconds=31)
    )
    # Mesmo antes da varredura, o snapshot já não mostra as vencidas (filtro na leitura)
    shown = {a["id"] for a in build_snapshot(dm_member)["areas"]}
    assert shown == {str(keeper.pk)}
    assert areas.expire_areas(dm_member.table_id) is True
    assert list(AreaEffect.objects.values_list("pk", flat=True)) == [keeper.pk]


def test_deleting_caster_token_keeps_area(dm_member, player_member, big_map, my_token):
    area, _ = areas.create_area(player_member, fireball(caster_token_id=str(my_token.pk)))
    assert str(my_token.pk) in area.affected_token_ids
    items.delete_item(dm_member, my_token.pk)
    area.refresh_from_db()
    assert area.caster_token_id is None and area.created_by == player_member
    assert area.affected_token_ids == []


def test_activating_another_map_removes_areas(dm_member, big_map):
    areas.create_area(dm_member, fireball())
    other, _ = maps.create_map(dm_member, "Outro", 10, 10)
    maps.activate_map(dm_member, other.pk)
    assert not AreaEffect.objects.exists()


def test_snapshot_includes_areas_and_server_time(dm_member, player_member, big_map, my_token):
    area, _ = areas.create_area(player_member, fireball(caster_token_id=str(my_token.pk)))
    snap = build_snapshot(dm_member)
    assert snap["server_time"].endswith("Z")
    (shown,) = snap["areas"]
    assert shown["id"] == str(area.pk) and shown["origin"] == {"x": 10, "y": 10}
    assert shown["shape"] == "sphere" and shown["status"] == "preview" and shown["can_edit"]


# --- Tempo real (WebSocket) -------------------------------------------------------------------


@pytest.fixture
def ws(transactional_db):
    """Helpers do test_board_realtime (conexão com caixa de entrada)."""
    from tests import test_board_realtime as rt

    return rt


def _run(coro):
    import asyncio

    return asyncio.run(coro)


@pytest.mark.django_db(transaction=True)
def test_ws_create_preview_confirm_flow(
    ws, dm_user, dm_member, player_user, player_member, big_map, mk_item
):
    target = mk_item(name="Alvo", x=20, y=20)
    hidden = mk_item(name="Oculto", x=21, y=21, visible_to_players=False)

    async def scenario():
        dm, start = await ws.join(dm_user, big_map.table_id)
        player, _ = await ws.join(player_user, big_map.table_id)
        created = await dm.request("area.create", fireball())
        area_id = created["payload"]["area"]["id"]
        seen = await player.next_of("area.updated")
        # Posicionando: efêmero, sem seq, com os atingidos já calculados
        await dm.send(
            ws.cmd("area.update", {"area_id": area_id, "changes": {"origin": {"x": 21, "y": 21}}})
        )
        moving = await player.next_of("area.updated")
        dm_moving = await dm.next_of("area.updated")
        while not dm_moving.get("transient"):  # pula o evento da criação
            dm_moving = await dm.next_of("area.updated")
        confirmed = await dm.request("area.confirm", {"area_id": area_id, "ttl_seconds": 120})
        final = await player.next_of("area.updated")
        await ws.close_all(dm, player)
        return start["seq"], created, seen, moving, dm_moving, confirmed, final

    start, created, seen, moving, dm_moving, confirmed, final = _run(scenario())
    assert created["type"] == "ack" and created["payload"]["seq"] == start + 1
    assert seen["seq"] == start + 1 and seen["payload"]["area"]["status"] == "preview"
    assert moving["transient"] is True and "seq" not in moving
    assert moving["payload"]["area"]["origin"] == {"x": 21, "y": 21}
    assert moving["payload"]["area"]["affected_token_ids"] == [str(target.pk)]  # sem o oculto
    assert set(dm_moving["payload"]["area"]["affected_token_ids"]) == {
        str(target.pk),
        str(hidden.pk),
    }
    assert confirmed["payload"]["seq"] == start + 2
    area = final["payload"]["area"]
    assert final["seq"] == start + 2 and area["status"] == "active"
    assert area["origin"] == {"x": 21, "y": 21}  # o confirm grava a última posição do preview
    assert area["expires_at"].endswith("Z")
    db_area = AreaEffect.objects.get()
    assert (float(db_area.origin_x), db_area.status) == (21, "active")


@pytest.mark.django_db(transaction=True)
def test_ws_preview_is_not_written_on_every_update(ws, dm_user, dm_member, big_map):
    async def scenario():
        dm, _ = await ws.join(dm_user, big_map.table_id)
        created = await dm.request("area.create", fireball())
        area_id = created["payload"]["area"]["id"]
        await dm.request("area.update", {"area_id": area_id, "changes": {"size": 6}})
        await dm.disconnect()
        return area_id

    _run(scenario())
    # Ao desconectar, o preview do criador é removido (abandonado)
    assert not AreaEffect.objects.exists()


@pytest.mark.django_db(transaction=True)
def test_ws_player_cannot_touch_others_area(
    ws, dm_user, dm_member, player_user, player_member, big_map
):
    area, _ = areas.create_area(dm_member, fireball())
    areas.confirm_area(dm_member, area.pk, 600)

    async def scenario():
        player, _ = await ws.join(player_user, big_map.table_id)
        replies = [
            await player.request("area.remove", {"area_id": str(area.pk)}),
            await player.request("area.recalculate", {"area_id": str(area.pk)}),
            await player.request(
                "area.update", {"area_id": str(area.pk), "base_version": 2, "changes": {"size": 2}}
            ),
        ]
        await player.disconnect()
        return replies

    assert {r["payload"]["code"] for r in _run(scenario())} == {"forbidden"}


@pytest.mark.django_db(transaction=True)
def test_ws_remove_and_expiry_reach_everyone(
    ws, dm_user, dm_member, player_user, player_member, big_map
):
    keep, _ = areas.create_area(dm_member, fireball())
    areas.confirm_area(dm_member, keep.pk, 30)
    gone, _ = areas.create_area(dm_member, fireball())
    areas.confirm_area(dm_member, gone.pk, None)

    async def scenario():
        dm, _ = await ws.join(dm_user, big_map.table_id)
        player, _ = await ws.join(player_user, big_map.table_id)
        await dm.request("area.remove", {"area_id": str(gone.pk)})
        removed = await player.next_of("area.removed")
        from channels.db import database_sync_to_async

        await database_sync_to_async(
            lambda: AreaEffect.objects.filter(pk=keep.pk).update(
                expires_at=timezone.now() - timedelta(seconds=1)
            )
        )()
        expired = await player.next_of("area.removed", timeout=4)
        await ws.close_all(dm, player)
        return removed, expired

    removed, expired = _run(scenario())
    assert removed["payload"] == {"area_id": str(gone.pk), "reason": "manual"} and removed["seq"]
    assert expired["payload"] == {"area_id": str(keep.pk), "reason": "expired"}
    assert not AreaEffect.objects.exists()


@pytest.mark.django_db(transaction=True)
def test_ws_duplicate_create_is_applied_once(ws, dm_user, dm_member, big_map):
    command_id = "11111111-2222-3333-4444-555555555555"

    async def scenario():
        dm, _ = await ws.join(dm_user, big_map.table_id)
        first = await dm.request("area.create", fireball(), cmd_id=command_id)
        again = await dm.request("area.create", fireball(), cmd_id=command_id)
        await dm.request(
            "area.confirm", {"area_id": first["payload"]["area"]["id"], "ttl_seconds": None}
        )
        await dm.disconnect()
        return first, again

    first, again = _run(scenario())
    assert first == again
    assert AreaEffect.objects.count() == 1


@pytest.mark.django_db(transaction=True)
def test_ws_idle_preview_is_kept_alive_by_its_creator(ws, dm_user, dm_member, big_map, monkeypatch):
    from apps.board import consumer_areas

    monkeypatch.setattr(consumer_areas, "KEEPALIVE_EVERY", 0.2)

    async def scenario():
        import asyncio

        from channels.db import database_sync_to_async

        dm, _ = await ws.join(dm_user, big_map.table_id)
        created = await dm.request("area.create", fireball())
        area_id = created["payload"]["area"]["id"]
        old = timezone.now() - timedelta(seconds=25)
        await database_sync_to_async(
            lambda: AreaEffect.objects.filter(pk=area_id).update(updated_at=old)
        )()
        await asyncio.sleep(1.5)  # a pessoa está escolhendo a duração, sem mexer
        refreshed = await database_sync_to_async(lambda: AreaEffect.objects.get(pk=area_id))()
        await dm.disconnect()
        return old, refreshed

    old, refreshed = _run(scenario())
    assert refreshed.updated_at > old + timedelta(seconds=20)


# --- any_part (§3.7.5) -------------------------------------------------------------------------


def test_any_part_sphere_counts_partial_overlap_but_not_tangent():
    ball = Shape("sphere", 10, 10, size=4)
    # (13,12)-(14,13): centro do quadrado a 4,3 do centro (fora no modo center), mas a quina
    # (13,12) fica a 3,6 (dentro): any_part pega
    assert not token_hit(ball, 13, 12, 1)
    assert token_hit(ball, 13, 12, 1, "any_part")
    # quadrado que só encosta no círculo (em x=14, y=10) não conta
    assert not token_hit(ball, 14, 9.5, 1, "any_part")
    assert not token_hit(ball, 20, 20, 1, "any_part")


def test_any_part_cone_and_line():
    cone = Shape("cone", 0, 5, direction_deg=0, size=6)  # para o leste, largura 6 na ponta
    # quadrado (4,2)-(5,3): o centro (4.5,2.5) tem |s|=2.5 > 2.25 (fora), mas a quina (5,3)
    # tem |s|=2 < 2.5 (dentro)
    assert not token_hit(cone, 4, 2, 1)
    assert token_hit(cone, 4, 2, 1, "any_part")
    # quadrado (5,1)-(6,2): só a quina (6,2) toca a borda do cone
    assert not token_hit(cone, 5, 1, 1, "any_part")
    # quadrado logo atrás da origem só encosta na ponta do cone
    assert not token_hit(cone, -1, 4.5, 1, "any_part")
    line = Shape("line", 0, 5, direction_deg=0, size=10, width=1)
    assert token_hit(line, 3, 5.2, 1, "any_part")  # pega a faixa por baixo
    assert not token_hit(line, 3, 5.5, 1, "any_part")  # só encosta na borda y=5,5


def test_any_part_large_token_and_diagonal():
    cube = Shape("cube", 4, 4, direction_deg=45, size=2)
    assert token_hit(cube, 4, 4, 2, "any_part")
    assert not token_hit(cube, 10, 10, 2, "any_part")


def test_area_cover_mode_any_part(dm_member, big_map, mk_item):
    edge = mk_item(name="Quina", x=13, y=12)  # centro fora do raio 4; quina dentro
    area, _ = areas.create_area(dm_member, fireball())
    assert str(edge.pk) not in area.affected_token_ids
    area, _ = areas.create_area(dm_member, fireball(cover_mode="any_part"))
    assert str(edge.pk) in area.affected_token_ids
    assert areas.serialize_area(area, dm_member)["cover_mode"] == "any_part"
    with pytest.raises(BoardError):
        areas.create_area(dm_member, fireball(cover_mode="metade"))


# --- Ajuste manual dos atingidos (RF-064) ------------------------------------------------------


def test_dm_overrides_affected_tokens_and_they_survive_recalculation(dm_member, big_map, mk_item):
    inside = mk_item(name="Dentro", x=9, y=9)
    outside = mk_item(name="Fora", x=30, y=30)
    area, _ = areas.create_area(dm_member, fireball())
    area, _ = areas.confirm_area(dm_member, area.pk, None)
    area, _ = areas.override_token(dm_member, area.pk, inside.pk, False)
    area, _ = areas.override_token(dm_member, area.pk, outside.pk, True)
    assert area.affected_token_ids == [str(outside.pk)]
    data = areas.serialize_area(area, dm_member)
    assert data["manual"] == {"add": [str(outside.pk)], "remove": [str(inside.pk)]}
    area, _ = areas.recalculate_area(dm_member, area.pk)
    assert area.affected_token_ids == [str(outside.pk)]
    # devolver à regra: só aquele token volta a seguir a geometria
    area, _ = areas.override_token(dm_member, area.pk, inside.pk, None)
    assert sorted(area.affected_token_ids) == sorted([str(inside.pk), str(outside.pk)])
    assert area.manual_overrides == {"add": [str(outside.pk)]}


def test_only_dm_overrides_and_only_confirmed(dm_member, player_member, big_map, my_token, mk_item):
    area, _ = areas.create_area(player_member, fireball(caster_token_id=str(my_token.pk)))
    with pytest.raises(BoardError) as exc:
        areas.override_token(dm_member, area.pk, my_token.pk, False)
    assert exc.value.code == "invalid_value"  # ainda em preview
    area, _ = areas.confirm_area(player_member, area.pk, 120)
    with pytest.raises(BoardError) as exc:
        areas.override_token(player_member, area.pk, my_token.pk, False)
    assert exc.value.code == "forbidden"
    with pytest.raises(BoardError) as exc:
        areas.override_token(dm_member, area.pk, "8b0d6c3a-0000-4000-8000-000000000000", True)
    assert exc.value.code == "item_not_found"


def test_override_hidden_token_not_leaked_to_players(dm_member, player_member, big_map, mk_item):
    hidden = mk_item(name="Espião", x=30, y=30, visible_to_players=False)
    area, _ = areas.create_area(dm_member, fireball())
    area, _ = areas.confirm_area(dm_member, area.pk, None)
    area, _ = areas.override_token(dm_member, area.pk, hidden.pk, True)
    player_view = areas.serialize_area(area, player_member)
    assert str(hidden.pk) not in player_view["affected_token_ids"]
    assert player_view["manual"] == {"add": [], "remove": []}


def test_deleting_token_cleans_overrides(dm_member, big_map, mk_item):
    from apps.board.services import items as item_services

    far = mk_item(name="Fora", x=30, y=30)
    area, _ = areas.create_area(dm_member, fireball())
    area, _ = areas.confirm_area(dm_member, area.pk, None)
    areas.override_token(dm_member, area.pk, far.pk, True)
    item_services.delete_item(dm_member, far.pk)
    area.refresh_from_db()
    assert area.manual_overrides == {} and area.affected_token_ids == []


@pytest.mark.django_db(transaction=True)
def test_ws_area_override(ws, dm_user, dm_member, big_map, mk_item):
    far = mk_item(name="Fora", x=30, y=30)
    area, _ = areas.create_area(dm_member, fireball())
    area, _ = areas.confirm_area(dm_member, area.pk, None)

    async def scenario():
        dm, _ = await ws.join(dm_user, big_map.table_id)
        reply = await dm.request(
            "area.override", {"area_id": str(area.pk), "token_id": str(far.pk), "hit": True}
        )
        bad = await dm.request("area.override", {"area_id": str(area.pk), "token_id": "x"})
        await dm.disconnect()
        return reply, bad

    reply, bad = _run(scenario())
    assert reply["type"] == "ack"
    assert reply["payload"]["area"]["manual"]["add"] == [str(far.pk)]
    assert bad["type"] == "error" and bad["payload"]["code"] == "invalid_message"
