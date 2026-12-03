import pytest
from django.urls import reverse

from apps.board.models import ItemControl, Map, MapItem
from apps.board.services import items, maps
from apps.board.services.errors import BoardError
from apps.board.services.snapshot import build_snapshot
from apps.tables import services as table_services
from tests.conftest import make_user

pytestmark = pytest.mark.django_db


def code_of(exc_info) -> str:
    return exc_info.value.code


# --- Mapas ---------------------------------------------------------------------------------------


def test_new_table_has_one_active_20x15_map(table):
    m = Map.objects.get(table=table)
    assert (m.is_active, m.cols, m.rows) == (True, 20, 15)


def test_activate_map_keeps_exactly_one_active(dm_member, table):
    second, _ = maps.create_map(dm_member, "Caverna", 30, 20)
    maps.activate_map(dm_member, second.pk)
    assert list(Map.objects.filter(table=table, is_active=True)) == [second]


def test_only_dm_manages_maps(player_member, dm_member):
    target = Map.objects.get(table=dm_member.table)
    for call in (
        lambda: maps.create_map(player_member, "x"),
        lambda: maps.update_map(player_member, target.pk, name="y"),
        lambda: maps.activate_map(player_member, target.pk),
        lambda: maps.delete_map(player_member, target.pk),
    ):
        with pytest.raises(BoardError) as exc:
            call()
        assert code_of(exc) == "forbidden"


@pytest.mark.parametrize("cols", [0, 101, "abc", None])
def test_map_size_validation(dm_member, cols):
    with pytest.raises(BoardError) as exc:
        maps.create_map(dm_member, "Mapa", cols, 10)
    assert code_of(exc) == "invalid_size"


def test_cannot_shrink_map_over_items(dm_member, mk_item):
    mk_item(x=15, y=2)
    active = Map.objects.get(table=dm_member.table, is_active=True)
    with pytest.raises(BoardError) as exc:
        maps.update_map(dm_member, active.pk, cols=10)
    assert code_of(exc) == "invalid_size"
    maps.update_map(dm_member, active.pk, cols=16)  # ainda cabe


def test_cannot_delete_active_map(dm_member):
    active = Map.objects.get(table=dm_member.table, is_active=True)
    with pytest.raises(BoardError) as exc:
        maps.delete_map(dm_member, active.pk)
    assert code_of(exc) == "in_use"


def test_cannot_touch_map_of_another_table(dm_member, outsider):
    other = table_services.create_table(outsider, "Outra")
    other_map = Map.objects.get(table=other)
    with pytest.raises(BoardError) as exc:
        maps.update_map(dm_member, other_map.pk, name="invadida")
    assert code_of(exc) == "not_found"


# --- Criação e edição de itens ---------------------------------------------------------------------


def test_dm_creates_items_of_all_kinds(dm_member, asset):
    token, _ = items.create_item(
        dm_member, {"kind": "token", "name": "Orc", "x": 1, "y": 1, "w": 2}
    )
    obj, _ = items.create_item(dm_member, {"kind": "object", "name": "Baú", "x": 5, "y": 5})
    img, _ = items.create_item(
        dm_member, {"kind": "map_image", "name": "Fundo", "w": 20, "h": 15, "asset_id": asset.pk}
    )
    assert (token.w, token.h) == (2, 2)  # token é quadrado
    assert obj.kind == "object" and img.asset_id == asset.pk


def test_player_cannot_create_update_or_delete(player_member, mk_item):
    item = mk_item()
    calls = [
        lambda: items.create_item(player_member, {"kind": "token", "name": "x"}),
        lambda: items.update_item(player_member, item.pk, item.version, {"name": "y"}),
        lambda: items.delete_item(player_member, item.pk),
    ]
    for call in calls:
        with pytest.raises(BoardError) as exc:
            call()
        assert code_of(exc) == "forbidden"
    assert MapItem.objects.filter(pk=item.pk, name="Goblin").exists()


@pytest.mark.parametrize(
    ("data", "expected"),
    [
        ({"w": 5}, "invalid_size"),  # token só 1 a 4
        ({"w": 2, "h": 1}, "invalid_size"),  # token não é retângulo
        ({"x": 19, "w": 2, "h": 2}, "out_of_bounds"),
        ({"y": -1}, "out_of_bounds"),
        ({"name": "  "}, "invalid_value"),
        ({"color": "vermelho"}, "invalid_value"),
        ({"rotation": "abc"}, "invalid_value"),
        ({"kind": "dragao"}, "invalid_value"),
        ({"x": "abc"}, "invalid_value"),
        ({"x": float("nan")}, "invalid_value"),
    ],
)
def test_item_validation(dm_member, data, expected):
    payload = {"kind": "token", "name": "Goblin", "x": 2, "y": 2, "w": 1, "h": 1, **data}
    with pytest.raises(BoardError) as exc:
        items.create_item(dm_member, payload)
    assert code_of(exc) == expected


def test_map_image_requires_asset(dm_member):
    with pytest.raises(BoardError) as exc:
        items.create_item(dm_member, {"kind": "map_image", "name": "Fundo", "w": 5, "h": 5})
    assert code_of(exc) == "invalid_value"


def test_asset_from_another_table_is_not_found(dm_member, outsider, make_upload):
    from apps.board.services import assets

    other = table_services.create_table(outsider, "Outra")
    foreign = assets.upload_asset(
        table_services.get_active_member(outsider, other.pk), make_upload()
    )
    with pytest.raises(BoardError) as exc:
        items.create_item(
            dm_member, {"kind": "object", "name": "x", "asset_id": foreign.pk, "w": 1, "h": 1}
        )
    assert code_of(exc) == "not_found"


def test_update_bumps_version_and_rejects_stale(dm_member, mk_item):
    item = mk_item()
    updated, _ = items.update_item(dm_member, item.pk, 1, {"name": "Hobgoblin", "w": 2})
    assert updated.version == 2 and updated.name == "Hobgoblin" and (updated.w, updated.h) == (2, 2)
    with pytest.raises(BoardError) as exc:
        items.update_item(dm_member, item.pk, 1, {"name": "Velho"})
    assert code_of(exc) == "stale_version"
    assert exc.value.detail["current"]["version"] == 2


def test_update_rejects_unknown_fields(dm_member, mk_item):
    item = mk_item()
    for field in ("kind", "version", "map_id", "id"):
        with pytest.raises(BoardError) as exc:
            items.update_item(dm_member, item.pk, 1, {field: "x"})
        assert code_of(exc) == "invalid_value"


def test_seq_increases_on_each_change(dm_member, table, mk_item):
    start = table.__class__.objects.get(pk=table.pk).seq
    item = mk_item()
    items.update_item(dm_member, item.pk, 1, {"name": "A"})
    items.move_item(dm_member, item.pk, 3, 3, 2)
    assert table.__class__.objects.get(pk=table.pk).seq == start + 3


# --- Controle e movimentação (RF-051) ------------------------------------------------------------


def test_dm_moves_anything_including_fractional(dm_member, mk_item):
    item = mk_item()
    moved, _ = items.move_item(dm_member, item.pk, "4.5", "6.25", 1)
    assert (float(moved.x), float(moved.y)) == (4.5, 6.25)


def test_any_player_moves_any_visible_item(dm_member, player_member, mk_item):
    mine = mk_item(controller_ids=[player_member.pk])
    theirs = mk_item(name="Orc")
    moved, _ = items.move_item(player_member, mine.pk, 5, 5, 1)
    assert (moved.x, moved.y, moved.version) == (5, 5, 2)
    moved, _ = items.move_item(player_member, theirs.pk, 5, 5, 1)  # modelo de confiança
    assert (moved.x, moved.y) == (5, 5)


def test_player_moves_freely_but_stays_in_bounds(player_member, mk_item):
    mine = mk_item(controller_ids=[player_member.pk])
    for x, y, expected in [
        (25, 3, "out_of_bounds"),
        (-1, 0, "out_of_bounds"),
    ]:
        with pytest.raises(BoardError) as exc:
            items.move_item(player_member, mine.pk, x, y, 1)
        assert code_of(exc) == expected
    moved, _ = items.move_item(player_member, mine.pk, 3.5, 4.25, 1)  # livre, sem encaixe
    assert (float(moved.x), float(moved.y)) == (3.5, 4.25)


def test_locked_item_cannot_be_moved_by_player(dm_member, player_member, mk_item):
    mine = mk_item(controller_ids=[player_member.pk], locked=True)
    with pytest.raises(BoardError) as exc:
        items.move_item(player_member, mine.pk, 5, 5, 1)
    assert code_of(exc) == "forbidden"
    items.move_item(dm_member, mine.pk, 5, 5, 1)  # mestre ainda move


def test_hidden_item_looks_nonexistent_to_player(player_member, mk_item):
    hidden = mk_item(controller_ids=[player_member.pk], visible_to_players=False)
    with pytest.raises(BoardError) as exc:
        items.move_item(player_member, hidden.pk, 5, 5, 1)
    assert code_of(exc) == "not_found"


def test_dm_lock_is_reread_on_the_next_move(dm_member, player_member, mk_item):
    """Cenário C4: a trava é relida do banco a cada comando."""
    mine = mk_item()
    items.move_item(player_member, mine.pk, 3, 3, 1)
    items.update_item(dm_member, mine.pk, 2, {"locked": True})
    with pytest.raises(BoardError) as exc:
        items.move_item(player_member, mine.pk, 4, 4, 3)
    assert code_of(exc) == "forbidden"


def test_stale_move_is_rejected_with_current_state(dm_member, player_member, mk_item):
    """Cenário C2: o mestre moveu antes; o movimento do jogador, com versão velha, não vale."""
    mine = mk_item(controller_ids=[player_member.pk])
    items.move_item(dm_member, mine.pk, 8, 8, 1)
    with pytest.raises(BoardError) as exc:
        items.move_item(player_member, mine.pk, 3, 3, 1)
    assert code_of(exc) == "stale_version"
    assert exc.value.detail["current"]["x"] == 8
    mine.refresh_from_db()
    assert (mine.x, mine.y) == (8, 8)


def test_player_can_move_map_images_too(dm_member, player_member, asset):
    img, _ = items.create_item(
        dm_member, {"kind": "map_image", "name": "Fundo", "w": 10, "h": 10, "asset_id": asset.pk}
    )
    moved, _ = items.move_item(player_member, img.pk, 1, 1, 1)
    assert (moved.x, moved.y) == (1, 1)


# --- adjust_item: ajustes abertos a todos (tamanho, giro, camada, trava) ---------------------------


def test_player_adjusts_size_rotation_layer_and_lock_of_any_item(player_member, mk_item):
    obj = mk_item(name="Orc")
    item, _ = items.adjust_item(player_member, obj.pk, 1, {"w": 2, "h": 2, "rotation": 90, "z": 3})
    assert (item.w, item.rotation, item.z) == (2, 90, 3)
    item, _ = items.adjust_item(player_member, obj.pk, item.version, {"locked": True})
    assert item.locked


def test_locked_item_only_accepts_unlock_from_players(dm_member, player_member, mk_item):
    obj = mk_item(locked=True)
    with pytest.raises(BoardError) as exc:
        items.adjust_item(player_member, obj.pk, 1, {"z": 5})
    assert code_of(exc) == "forbidden"
    item, _ = items.adjust_item(player_member, obj.pk, 1, {"locked": False})
    assert item.locked is False


def test_adjust_rejects_fields_only_the_dm_may_edit(player_member, mk_item):
    obj = mk_item()
    for field, value in [("name", "X"), ("visible_to_players", False), ("controller_ids", [])]:
        with pytest.raises(BoardError) as exc:
            items.adjust_item(player_member, obj.pk, 1, {field: value})
        assert code_of(exc) == "invalid_value"


def test_adjust_hidden_item_is_not_found_for_players(player_member, mk_item):
    hidden = mk_item(visible_to_players=False)
    with pytest.raises(BoardError) as exc:
        items.adjust_item(player_member, hidden.pk, 1, {"z": 1})
    assert code_of(exc) == "not_found"


def test_rotation_swaps_the_bounding_box(dm_member, asset):
    item, _ = _drop(dm_member, asset, w=20, h=10)  # 20x15: cabe
    with pytest.raises(BoardError) as exc:
        items.adjust_item(dm_member, item.pk, 1, {"rotation": 90})  # 10 de largura, 20 de altura
    assert code_of(exc) == "out_of_bounds"
    rotated, _ = items.adjust_item(dm_member, item.pk, 1, {"rotation": 90, "expand_map": True})
    active = Map.objects.get(table=dm_member.table, is_active=True)
    assert rotated.rotation == 90 and active.rows == 20
    assert rotated.y == 5  # empurrado para dentro: a caixa girada começaria em y=-5


def test_controllers_must_be_active_players_of_the_table(dm_member, mk_item, outsider):
    with pytest.raises(BoardError):
        mk_item(controller_ids=[dm_member.pk])  # mestre não é "controlador" de jogador
    stranger = table_services.create_table(outsider, "Outra")
    stranger_dm = table_services.get_active_member(outsider, stranger.pk)
    with pytest.raises(BoardError):
        mk_item(controller_ids=[stranger_dm.pk])


def test_removed_and_leaving_players_lose_control(dm_member, player_member, mk_item):
    item = mk_item(controller_ids=[player_member.pk])
    table_services.remove_member(dm_member, player_member.pk)
    assert not ItemControl.objects.filter(item=item).exists()


def test_cannot_act_on_item_of_another_table(dm_member, outsider, mk_item):
    other = table_services.create_table(outsider, "Outra")
    other_dm = table_services.get_active_member(outsider, other.pk)
    foreign, _ = items.create_item(other_dm, {"kind": "token", "name": "X", "x": 1, "y": 1})
    for call in (
        lambda: items.move_item(dm_member, foreign.pk, 3, 3, 1),
        lambda: items.update_item(dm_member, foreign.pk, 1, {"name": "hack"}),
        lambda: items.delete_item(dm_member, foreign.pk),
    ):
        with pytest.raises(BoardError) as exc:
            call()
        assert code_of(exc) == "not_found"


def test_items_of_inactive_map_are_out_of_reach(dm_member, mk_item):
    item = mk_item()
    other, _ = maps.create_map(dm_member, "Outro")
    maps.activate_map(dm_member, other.pk)
    with pytest.raises(BoardError) as exc:
        items.move_item(dm_member, item.pk, 3, 3, 1)
    assert code_of(exc) == "not_found"


# --- Trocar a imagem (RF-051b) -------------------------------------------------------------------


def test_player_sets_image_only_of_own_token(dm_member, player_member, mk_item, asset):
    mine = mk_item(controller_ids=[player_member.pk])
    theirs = mk_item(name="Orc")
    updated, _ = items.set_item_image(player_member, mine.pk, asset.pk, 1)
    assert updated.asset_id == asset.pk and updated.name == "Goblin"
    with pytest.raises(BoardError) as exc:
        items.set_item_image(player_member, theirs.pk, asset.pk, 1)
    assert code_of(exc) == "forbidden"


def test_player_cannot_set_image_of_objects_or_locked_tokens(
    dm_member, player_member, mk_item, asset
):
    obj = mk_item(kind="object", controller_ids=[player_member.pk])
    locked = mk_item(controller_ids=[player_member.pk], locked=True)
    for item in (obj, locked):
        with pytest.raises(BoardError) as exc:
            items.set_item_image(player_member, item.pk, asset.pk, 1)
        assert code_of(exc) == "forbidden"


# --- Snapshot por papel ---------------------------------------------------------------------------


def test_snapshot_hides_hidden_items_and_foreign_controllers(dm_member, player_member, mk_item):
    visible = mk_item(name="Visível", controller_ids=[player_member.pk])
    hidden = mk_item(name="Emboscada", visible_to_players=False)

    player_view = build_snapshot(player_member)
    ids = {i["id"] for i in player_view["items"]}
    assert str(visible.pk) in ids and str(hidden.pk) not in ids
    assert "maps" not in player_view
    mine = next(i for i in player_view["items"] if i["id"] == str(visible.pk))
    assert mine["controller_ids"] == [str(player_member.pk)] and mine["can_move"] is True
    assert "visible_to_players" not in mine

    dm_view = build_snapshot(dm_member)
    assert {str(visible.pk), str(hidden.pk)} <= {i["id"] for i in dm_view["items"]}
    assert len(dm_view["maps"]) == 1


def test_snapshot_does_not_leak_other_players_controllers(dm_member, player_member, mk_item):
    other_user = make_user("outro@example.com")
    invite = table_services.create_invite(dm_member)
    other, _ = table_services.join_with_code(other_user, invite.code)
    item = mk_item(controller_ids=[other.pk])
    view = build_snapshot(player_member)
    entry = next(i for i in view["items"] if i["id"] == str(item.pk))
    assert entry["controller_ids"] == [] and entry["can_set_image"] is False
    assert str(other.pk) not in repr(view["items"])


def test_snapshot_has_no_asset_files_of_other_tables(dm_member, outsider, make_upload):
    from apps.board.services import assets

    other = table_services.create_table(outsider, "Outra")
    assets.upload_asset(table_services.get_active_member(outsider, other.pk), make_upload())
    assert build_snapshot(dm_member)["assets"] == []


def test_api_move_url_names_exist():
    assert reverse("board:api-item-move", args=["8b0d6c3a-0000-4000-8000-000000000000"] * 2)


# --- Imagem de mapa solta no tabuleiro: tamanho natural e mapa que cresce -------------------------


def _drop(dm_member, asset, **extra):
    data = {"kind": "map_image", "name": "Mapa", "x": 0, "y": 0, "asset_id": str(asset.pk)}
    return items.create_item(dm_member, {**data, **extra})


def test_dropped_map_image_grows_the_map_to_fit(dm_member, asset):
    active = Map.objects.get(table=dm_member.table, is_active=True)
    assert (active.cols, active.rows) == (20, 15)
    item, _ = _drop(dm_member, asset, w=30, h=22.5, expand_map=True)
    active.refresh_from_db()
    assert (active.cols, active.rows) == (30, 23)
    assert (float(item.w), float(item.h)) == (30, 22.5)


def test_dropped_map_image_never_shrinks_the_map(dm_member, asset):
    _drop(dm_member, asset, w=5, h=5, expand_map=True)
    active = Map.objects.get(table=dm_member.table, is_active=True)
    assert (active.cols, active.rows) == (20, 15)


def test_oversized_map_image_is_scaled_down_to_the_limit(dm_member, asset):
    item, _ = _drop(dm_member, asset, w=200, h=100, expand_map=True)
    active = Map.objects.get(table=dm_member.table, is_active=True)
    assert (active.cols, active.rows) == (100, 50)
    assert float(item.w) == 100 and float(item.h) == 50  # proporção mantida


def test_map_image_without_expand_flag_still_fails_out_of_bounds(dm_member, asset):
    with pytest.raises(BoardError) as exc:
        _drop(dm_member, asset, w=30, h=10)
    assert exc.value.code == "out_of_bounds"


def test_resizing_map_image_can_grow_the_map(dm_member, asset):
    item, _ = _drop(dm_member, asset, w=10, h=10)
    items.update_item(dm_member, item.pk, item.version, {"w": 40, "h": 25, "expand_map": True})
    active = Map.objects.get(table=dm_member.table, is_active=True)
    assert (active.cols, active.rows) == (40, 25)


def test_player_cannot_use_expand_map(player_member, dm_member, asset):
    item, _ = _drop(dm_member, asset, w=10, h=10)
    with pytest.raises(BoardError) as exc:
        items.update_item(player_member, item.pk, item.version, {"w": 40, "expand_map": True})
    assert exc.value.status == 403


def test_rotation_is_free_360_and_normalized(dm_member, mk_item):
    obj = mk_item()
    item, _ = items.adjust_item(dm_member, obj.pk, 1, {"rotation": 47})
    assert item.rotation == 47
    item, _ = items.adjust_item(dm_member, obj.pk, item.version, {"rotation": 360})
    assert item.rotation == 0
    item, _ = items.adjust_item(dm_member, obj.pk, item.version, {"rotation": -90})
    assert item.rotation == 270


def test_diagonal_rotation_uses_the_rotated_bounding_box(dm_member, mk_item):
    # 2x2 a 45° ocupa ~2,83 de lado: encostado na borda esquerda não cabe mais
    obj = mk_item(x=0, y=5, w=2, h=2, kind="object")
    with pytest.raises(BoardError) as exc:
        items.adjust_item(dm_member, obj.pk, 1, {"rotation": 45})
    assert code_of(exc) == "out_of_bounds"
    items.adjust_item(dm_member, obj.pk, 1, {"rotation": 45, "x": 1})


# --- Duplicar (RF-049) -------------------------------------------------------------------------


def test_duplicate_copies_without_controllers_one_square_over(dm_member, player_member, mk_item):
    orc = mk_item(name="Orc", x=2, y=2, controller_ids=[player_member.pk], color="#e5484d")
    copy, _ = items.duplicate_item(dm_member, orc.pk)
    assert copy.pk != orc.pk
    assert copy.name == "Orc 2"
    assert (copy.x, copy.y) == (3, 2)
    assert copy.color == "#e5484d" and copy.w == orc.w
    assert not ItemControl.objects.filter(item=copy).exists()
    again, _ = items.duplicate_item(dm_member, copy.pk)
    assert again.name == "Orc 3"


def test_duplicate_at_right_edge_goes_elsewhere(dm_member, mk_item):
    active = Map.objects.get(table_id=dm_member.table_id, is_active=True)
    edge = mk_item(x=active.cols - 1, y=0)
    copy, _ = items.duplicate_item(dm_member, edge.pk)
    assert (copy.x, copy.y) == (active.cols - 1, 1)


def test_only_dm_duplicates(player_member, mk_item):
    orc = mk_item()
    with pytest.raises(BoardError) as exc:
        items.duplicate_item(player_member, orc.pk)
    assert exc.value.code == "forbidden"


def test_duplicate_api(login, dm_user, dm_member, mk_item):
    orc = mk_item(name="Orc")
    client = login(dm_user)
    url = reverse("board:api-item-duplicate", args=[dm_member.table_id, orc.pk])
    resp = client.post(url, content_type="application/json")
    assert resp.status_code == 200
    assert resp.json()["item"]["name"] == "Orc 2"


# --- Condições e efeitos de status ----------------------------------------------------------------


def test_dm_sets_conditions_and_snapshot_carries_catalog(dm_member, mk_item):
    item = mk_item()
    updated, _ = items.set_item_conditions(
        dm_member, item.pk, ["rage", "poisoned", "exhaustion:3", "rage"], 1
    )
    assert updated.conditions == ["rage", "poisoned", "exhaustion:3"]  # sem repetição
    snap = build_snapshot(dm_member)
    assert snap["items"][0]["conditions"] == ["rage", "poisoned", "exhaustion:3"]
    keys = {c["key"] for c in snap["config"]["conditions"]["items"]}
    assert {"rage", "blinded", "exhaustion", "dead"} <= keys


def test_player_sets_conditions_only_on_own_token(dm_member, player_member, mk_item):
    mine = mk_item(controller_ids=[player_member.pk])
    theirs = mk_item(name="Orc")
    items.set_item_conditions(player_member, mine.pk, ["prone"], 1)
    with pytest.raises(BoardError) as exc:
        items.set_item_conditions(player_member, theirs.pk, ["prone"], 1)
    assert code_of(exc) == "forbidden"


def test_conditions_are_validated(dm_member, mk_item):
    item = mk_item()
    for bad in (["voando_alto"], ["exhaustion"], ["exhaustion:7"], ["rage:2"], "rage", [1]):
        with pytest.raises(BoardError) as exc:
            items.set_item_conditions(dm_member, item.pk, bad, 1)
        assert code_of(exc) == "invalid_value"
    with pytest.raises(BoardError) as exc:
        items.set_item_conditions(dm_member, item.pk, ["rage"], 99)
    assert code_of(exc) == "stale_version"
    cleared, _ = items.set_item_conditions(dm_member, item.pk, [], 1)
    assert cleared.conditions == []


def test_objects_have_no_conditions(dm_member, mk_item):
    obj = mk_item(kind="object", name="Baú")
    with pytest.raises(BoardError) as exc:
        items.set_item_conditions(dm_member, obj.pk, ["prone"], 1)
    assert code_of(exc) == "forbidden"


# --- Condições e efeitos de status ----------------------------------------------------------------


def test_dm_sets_conditions_and_snapshot_carries_catalog(dm_member, mk_item):
    item = mk_item()
    updated, _ = items.set_item_conditions(
        dm_member, item.pk, ["rage", "poisoned", "exhaustion:3", "rage"], 1
    )
    assert updated.conditions == ["rage", "poisoned", "exhaustion:3"]  # sem repetição
    snap = build_snapshot(dm_member)
    assert snap["items"][0]["conditions"] == ["rage", "poisoned", "exhaustion:3"]
    keys = {c["key"] for c in snap["config"]["conditions"]["items"]}
    assert {"rage", "blinded", "exhaustion", "dead"} <= keys


def test_player_sets_conditions_only_on_own_token(dm_member, player_member, mk_item):
    mine = mk_item(controller_ids=[player_member.pk])
    theirs = mk_item(name="Orc")
    items.set_item_conditions(player_member, mine.pk, ["prone"], 1)
    with pytest.raises(BoardError) as exc:
        items.set_item_conditions(player_member, theirs.pk, ["prone"], 1)
    assert code_of(exc) == "forbidden"


def test_conditions_are_validated(dm_member, mk_item):
    item = mk_item()
    for bad in (["voando_alto"], ["exhaustion"], ["exhaustion:7"], ["rage:2"], "rage", [1]):
        with pytest.raises(BoardError) as exc:
            items.set_item_conditions(dm_member, item.pk, bad, 1)
        assert code_of(exc) == "invalid_value"
    with pytest.raises(BoardError) as exc:
        items.set_item_conditions(dm_member, item.pk, ["rage"], 99)
    assert code_of(exc) == "stale_version"
    cleared, _ = items.set_item_conditions(dm_member, item.pk, [], 1)
    assert cleared.conditions == []


def test_objects_have_no_conditions(dm_member, mk_item):
    obj = mk_item(kind="object", name="Baú")
    with pytest.raises(BoardError) as exc:
        items.set_item_conditions(dm_member, obj.pk, ["prone"], 1)
    assert code_of(exc) == "forbidden"
