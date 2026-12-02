"""WebSocket da mesa: o servidor empurra o estado de cada item para cada participante."""

import asyncio

import pytest
from channels.db import database_sync_to_async
from channels.layers import get_channel_layer
from channels.routing import URLRouter
from channels.testing import WebsocketCommunicator

from apps.board.routing import websocket_urlpatterns
from apps.board.services import items
from tests.conftest import make_user

pytestmark = pytest.mark.django_db(transaction=True)

APP = URLRouter(websocket_urlpatterns)


def communicator(user, table_id):
    comm = WebsocketCommunicator(APP, f"/ws/mesas/{table_id}/")
    comm.scope["user"] = user
    return comm


def run(coro):
    return asyncio.run(coro)


def test_player_receives_item_moves_live(table, dm_member, player_member, player_user, mk_item):
    item = mk_item()

    async def scenario():
        comm = communicator(player_user, table.pk)
        connected, _ = await comm.connect()
        assert connected
        await database_sync_to_async(items.move_item)(dm_member, item.pk, 4.5, 3.25, 1)
        event = await comm.receive_json_from(timeout=3)
        await comm.disconnect()
        return event

    event = run(scenario())
    assert event["type"] == "item"
    assert event["item"]["id"] == str(item.pk)
    assert (event["item"]["x"], event["item"]["y"]) == (4.5, 3.25)
    assert event["item"]["version"] == 2


def test_hidden_item_is_reported_as_removed_to_players(
    table, dm_member, player_member, player_user, mk_item
):
    item = mk_item()

    async def scenario():
        comm = communicator(player_user, table.pk)
        await comm.connect()
        await database_sync_to_async(items.update_item)(
            dm_member, item.pk, 1, {"visible_to_players": False}
        )
        event = await comm.receive_json_from(timeout=3)
        await comm.disconnect()
        return event

    event = run(scenario())
    assert event == {"type": "removed", "id": str(item.pk)}


def test_outsider_cannot_connect(table, outsider):
    async def scenario():
        comm = communicator(outsider, table.pk)
        connected, code = await comm.connect()
        return connected, code

    connected, code = run(scenario())
    assert connected is False and code == 4404


def test_anonymous_cannot_connect(table):
    from django.contrib.auth.models import AnonymousUser

    async def scenario():
        comm = WebsocketCommunicator(APP, f"/ws/mesas/{table.pk}/")
        comm.scope["user"] = AnonymousUser()
        return await comm.connect()

    connected, code = run(scenario())
    assert connected is False and code == 4401


def test_events_do_not_cross_tables(table, dm_member, player_member, player_user, mk_item):
    other_dm = make_user("outro-mestre@example.com")
    from apps.tables import services

    other_table = services.create_table(other_dm, "Outra mesa")
    other_member = services.get_active_member(other_dm, other_table.pk)
    foreign = items.create_item(
        other_member, {"kind": "token", "name": "X", "x": 1, "y": 1, "w": 1, "h": 1}
    )[0]

    async def scenario():
        comm = communicator(player_user, table.pk)
        await comm.connect()
        await database_sync_to_async(items.move_item)(other_member, foreign.pk, 2, 2, 1)
        silent = await comm.receive_nothing(timeout=0.5)
        await comm.disconnect()
        return silent

    assert run(scenario()) is True
    assert get_channel_layer() is not None


# --- Arrasto ao vivo: posição provisória sem tocar o banco ----------------------------------------


def _drag(item, x=3.5, y=4.5):
    return {"type": "drag", "id": str(item.pk), "x": x, "y": y}


def test_live_drag_reaches_others_but_not_the_sender(
    table, dm_user, dm_member, player_member, player_user, mk_item
):
    item = mk_item()

    async def scenario():
        dm, player = communicator(dm_user, table.pk), communicator(player_user, table.pk)
        await dm.connect()
        await player.connect()
        await player.send_json_to(_drag(item))
        got = await dm.receive_json_from(timeout=3)
        echo = await player.receive_nothing(timeout=0.4)
        await dm.disconnect()
        await player.disconnect()
        return got, echo

    got, echo = run(scenario())
    assert got == {"type": "drag", "id": str(item.pk), "x": 3.5, "y": 4.5}
    assert echo is True


def test_live_drag_is_not_persisted(table, dm_user, dm_member, player_member, player_user, mk_item):
    item = mk_item()

    async def scenario():
        player = communicator(player_user, table.pk)
        await player.connect()
        await player.send_json_to(_drag(item))
        await asyncio.sleep(0.2)
        await player.disconnect()

    run(scenario())
    item.refresh_from_db()
    assert (float(item.x), float(item.y), item.version) == (2, 2, 1)


def test_hidden_item_drag_is_not_leaked_to_players(
    table, dm_user, dm_member, player_member, player_user, mk_item
):
    item = mk_item(visible_to_players=False)

    async def scenario():
        dm, player = communicator(dm_user, table.pk), communicator(player_user, table.pk)
        await dm.connect()
        await player.connect()
        await dm.send_json_to(_drag(item))
        silent = await player.receive_nothing(timeout=0.5)
        await dm.disconnect()
        await player.disconnect()
        return silent

    assert run(scenario()) is True


def test_locked_item_drag_from_player_is_dropped(
    table, dm_user, dm_member, player_member, player_user, mk_item
):
    item = mk_item(locked=True)

    async def scenario():
        dm, player = communicator(dm_user, table.pk), communicator(player_user, table.pk)
        await dm.connect()
        await player.connect()
        await player.send_json_to(_drag(item))
        silent = await dm.receive_nothing(timeout=0.5)
        await dm.disconnect()
        await player.disconnect()
        return silent

    assert run(scenario()) is True


def test_malformed_drag_messages_are_ignored(table, dm_user, dm_member, mk_item):
    item = mk_item()

    async def scenario():
        dm = communicator(dm_user, table.pk)
        await dm.connect()
        for bad in [
            {"type": "drag"},
            {"type": "drag", "id": "nao-e-uuid", "x": 1, "y": 1},
            {"type": "drag", "id": str(item.pk), "x": "abc", "y": 1},
            {"type": "drag", "id": str(item.pk), "x": float("inf"), "y": 1},
            {"type": "drag", "id": str(item.pk), "x": 99999, "y": 1},
        ]:
            await dm.send_json_to(bad)
        await asyncio.sleep(0.1)
        alive = await dm.receive_nothing(timeout=0.2)
        await dm.disconnect()
        return alive

    assert run(scenario()) is True
