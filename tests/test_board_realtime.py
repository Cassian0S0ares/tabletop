"""Tempo real (Fase 3): protocolo WebSocket da §7, cenários de conflito C1–C6, presença,
reconexão por snapshot, `seq` sem lacunas e convergência (RF-059)."""

import asyncio
import json
import uuid

import pytest
from channels.db import database_sync_to_async
from channels.routing import URLRouter
from channels.testing import WebsocketCommunicator
from django.core.cache import cache

from apps.board import presence
from apps.board.models import MapItem
from apps.board.routing import websocket_urlpatterns
from apps.board.services import items, maps
from apps.tables import services as table_services
from apps.tables.models import Table
from tests.conftest import make_user

pytestmark = pytest.mark.django_db(transaction=True)

APP = URLRouter(websocket_urlpatterns)
db = database_sync_to_async


@pytest.fixture(autouse=True)
def _clear_cache():
    cache.clear()  # leases e idempotência ficam no cache: cada teste começa limpo
    yield
    cache.clear()


@pytest.fixture
def player2(invite):
    user = make_user("ana@example.com", "Ana")
    member, _ = table_services.join_with_code(user, invite.code)
    return user, member


def run(coro):
    return asyncio.run(coro)


def communicator(user, table_id):
    comm = WebsocketCommunicator(APP, f"/ws/mesas/{table_id}/")
    comm.scope["user"] = user
    return comm


class Client:
    """Conexão de teste com caixa de entrada: esperar a resposta de um comando não descarta os
    eventos que chegaram antes dela."""

    def __init__(self, comm):
        self.comm = comm
        self.inbox = []

    async def recv(self, timeout=3):
        """Próxima mensagem. Sem nada em `timeout` s: TimeoutError (sem derrubar a aplicação,
        como faria o timeout do próprio receive_json_from)."""
        if self.inbox:
            return self.inbox.pop(0)
        if await self.comm.receive_nothing(timeout=timeout):
            raise TimeoutError
        return await self.comm.receive_json_from()

    async def next_of(self, *types, timeout=3):
        """Próxima mensagem de um dos tipos pedidos (as outras são descartadas)."""
        while True:
            msg = await self.recv(timeout)
            if msg["type"] in types:
                return msg

    async def quiet(self, *types, timeout=0.4):
        """True se nenhuma mensagem dos tipos pedidos chegar no intervalo."""
        try:
            while True:
                if (await self.recv(timeout))["type"] in types:
                    return False
        except TimeoutError:
            return True

    async def send(self, message):
        await self.comm.send_json_to(message)

    async def request(self, kind, payload=None, cmd_id=None):
        message = cmd(kind, payload, cmd_id)
        await self.comm.send_json_to(message)
        while True:
            reply = await self.comm.receive_json_from(timeout=3)
            if reply["type"] in ("ack", "error") and reply.get("reply_to") == message["id"]:
                return reply
            self.inbox.append(reply)

    async def closed_code(self):
        """Espera o servidor fechar a conexão e devolve o código."""
        while True:
            output = await self.comm.receive_output(timeout=3)
            if output["type"] == "websocket.close":
                await self.comm.wait()
                return output.get("code")

    async def disconnect(self):
        await self.comm.disconnect()


async def join(user, table_id):
    """Conecta e devolve (cliente, snapshot inicial)."""
    comm = communicator(user, table_id)
    connected, _ = await comm.connect()
    assert connected
    snap = await comm.receive_json_from(timeout=3)
    assert snap["type"] == "state.snapshot"
    return Client(comm), snap


def cmd(kind, payload=None, cmd_id=None):
    return {"v": 1, "type": kind, "id": cmd_id or str(uuid.uuid4()), "payload": payload or {}}


async def close_all(*clients):
    for client in clients:
        await client.disconnect()


def current_seq(table):
    return Table.objects.values_list("seq", flat=True).get(pk=table.pk)


# --- Conexão e snapshot ----------------------------------------------------------------------


def test_connect_sends_snapshot_with_seq_and_presence(table, player_member, player_user, mk_item):
    item = mk_item()

    async def scenario():
        comm, snap = await join(player_user, table.pk)
        await comm.disconnect()
        return snap

    snap = run(scenario())
    assert snap["seq"] == current_seq(table)
    assert [i["id"] for i in snap["payload"]["items"]] == [str(item.pk)]
    me = next(m for m in snap["payload"]["members"] if m["id"] == str(player_member.pk))
    assert me["online"] is True


def test_outsider_cannot_connect(table, outsider):
    async def scenario():
        return await communicator(outsider, table.pk).connect()

    assert run(scenario()) == (False, 4404)


def test_anonymous_cannot_connect(table):
    from django.contrib.auth.models import AnonymousUser

    async def scenario():
        return await communicator(AnonymousUser(), table.pk).connect()

    assert run(scenario()) == (False, 4401)


def test_sync_request_returns_fresh_snapshot(table, dm_member, player_member, player_user, mk_item):
    item = mk_item()

    async def scenario():
        comm, _ = await join(player_user, table.pk)
        await db(items.move_item)(dm_member, item.pk, 5, 5, 1)
        await comm.send(cmd("sync.request"))
        snap = await comm.next_of("state.snapshot")
        await comm.disconnect()
        return snap

    snap = run(scenario())
    assert snap["payload"]["items"][0]["x"] == 5
    assert snap["seq"] == current_seq(table)


def test_ping_gets_pong(table, player_member, player_user):
    async def scenario():
        comm, _ = await join(player_user, table.pk)
        await comm.send(cmd("ping"))
        pong = await comm.next_of("pong")
        await comm.disconnect()
        return pong

    assert run(scenario()) == {"type": "pong"}


# --- Eventos persistentes com seq ------------------------------------------------------------


def test_events_carry_consecutive_seq(table, dm_member, player_member, player_user, mk_item):
    item = mk_item()

    async def scenario():
        comm, snap = await join(player_user, table.pk)
        await db(items.move_item)(dm_member, item.pk, 4.5, 3.25, 1)
        moved = await comm.next_of("item.updated", "item.deleted")
        created = (await db(items.create_item)(dm_member, {"kind": "token", "name": "B"}))[0]
        added = await comm.next_of("item.updated", "item.deleted")
        await db(items.delete_item)(dm_member, created.pk)
        deleted = await comm.next_of("item.updated", "item.deleted")
        await comm.disconnect()
        return snap["seq"], moved, added, deleted, created

    start, moved, added, deleted, created = run(scenario())
    assert [moved["seq"], added["seq"], deleted["seq"]] == [start + 1, start + 2, start + 3]
    assert moved["type"] == "item.updated"
    assert (moved["payload"]["item"]["x"], moved["payload"]["item"]["y"]) == (4.5, 3.25)
    assert moved["payload"]["item"]["version"] == 2
    assert added["payload"]["item"]["id"] == str(created.pk)
    assert deleted == {
        "type": "item.deleted",
        "seq": start + 3,
        "payload": {"item_id": str(created.pk)},
    }


def test_hidden_item_reaches_players_as_deleted_keeping_seq(
    table, dm_member, player_member, player_user, mk_item
):
    item = mk_item()

    async def scenario():
        comm, snap = await join(player_user, table.pk)
        await db(items.update_item)(dm_member, item.pk, 1, {"visible_to_players": False})
        event = await comm.next_of("item.updated", "item.deleted")
        await comm.disconnect()
        return snap["seq"], event

    start, event = run(scenario())
    assert event == {"type": "item.deleted", "seq": start + 1, "payload": {"item_id": str(item.pk)}}


def test_map_activation_pushes_snapshot(table, dm_member, player_member, player_user):
    new_map, _ = maps.create_map(dm_member, "Caverna", 12, 8)

    async def scenario():
        comm, _ = await join(player_user, table.pk)
        await db(maps.activate_map)(dm_member, new_map.pk)
        snap = await comm.next_of("state.snapshot")
        await comm.disconnect()
        return snap

    snap = run(scenario())
    assert snap["payload"]["map"]["id"] == str(new_map.pk)
    assert snap["seq"] == current_seq(table)


def test_events_do_not_cross_tables(table, player_member, player_user):
    other_dm = make_user("outro-mestre@example.com")
    other_table = table_services.create_table(other_dm, "Outra mesa")
    other_member = table_services.get_active_member(other_dm, other_table.pk)
    foreign = items.create_item(other_member, {"kind": "token", "name": "X", "x": 1, "y": 1})[0]

    async def scenario():
        comm, _ = await join(player_user, table.pk)
        await db(items.move_item)(other_member, foreign.pk, 2, 2, 1)
        silent = await comm.quiet("item.updated", "item.deleted")
        await comm.disconnect()
        return silent

    assert run(scenario()) is True


# --- Arrasto: lease e pré-visualização efêmera ------------------------------------------------


def test_drag_reaches_others_but_not_sender_and_is_not_persisted(
    table, dm_user, dm_member, player_member, player_user, mk_item
):
    item = mk_item()

    async def scenario():
        dm, _ = await join(dm_user, table.pk)
        player, _ = await join(player_user, table.pk)
        assert (await player.request("item.grab", {"item_id": str(item.pk)}))["type"] == "ack"
        await dm.next_of("item.grabbed")
        await player.send(cmd("item.drag", {"item_id": str(item.pk), "x": 3.5, "y": 4.5}))
        got = await dm.next_of("item.dragging")
        echo = await player.quiet("item.dragging")
        await close_all(dm, player)
        return got, echo

    got, echo = run(scenario())
    assert got["payload"] == {
        "item_id": str(item.pk),
        "x": 3.5,
        "y": 4.5,
        "by": str(player_member.pk),
    }
    assert "seq" not in got
    assert echo is True
    item.refresh_from_db()
    assert (float(item.x), float(item.y), item.version) == (2, 2, 1)


def test_drag_without_lease_is_dropped(
    table, dm_user, dm_member, player_member, player_user, mk_item
):
    item = mk_item()

    async def scenario():
        dm, _ = await join(dm_user, table.pk)
        player, _ = await join(player_user, table.pk)
        await player.send(cmd("item.drag", {"item_id": str(item.pk), "x": 3, "y": 3}))
        silent = await dm.quiet("item.dragging")
        await close_all(dm, player)
        return silent

    assert run(scenario()) is True


def test_hidden_item_drag_is_not_leaked_to_players(
    table, dm_user, dm_member, player_member, player_user, mk_item
):
    item = mk_item(visible_to_players=False)

    async def scenario():
        dm, _ = await join(dm_user, table.pk)
        player, _ = await join(player_user, table.pk)
        await dm.request("item.grab", {"item_id": str(item.pk)})
        await dm.send(cmd("item.drag", {"item_id": str(item.pk), "x": 3, "y": 3}))
        silent = await player.quiet("item.grabbed", "item.dragging")
        await close_all(dm, player)
        return silent

    assert run(scenario()) is True


def test_player_cannot_grab_locked_item(table, dm_member, player_member, player_user, mk_item):
    item = mk_item(locked=True)

    async def scenario():
        player, _ = await join(player_user, table.pk)
        reply = await player.request("item.grab", {"item_id": str(item.pk)})
        await player.disconnect()
        return reply

    reply = run(scenario())
    assert reply["type"] == "error" and reply["payload"]["code"] == "forbidden"


def test_disconnect_releases_lease(table, dm_member, player_member, player_user, player2, mk_item):
    item = mk_item()
    ana_user, _ = player2

    async def scenario():
        player, _ = await join(player_user, table.pk)
        await player.request("item.grab", {"item_id": str(item.pk)})
        ana, _ = await join(ana_user, table.pk)
        await player.disconnect()
        released = await ana.next_of("item.released")
        reply = await ana.request("item.grab", {"item_id": str(item.pk)})
        await ana.disconnect()
        return released, reply

    released, reply = run(scenario())
    assert released["payload"]["item_id"] == str(item.pk)
    assert reply["type"] == "ack"


# --- item.move pelo WebSocket ----------------------------------------------------------------


def test_move_over_websocket_acks_and_broadcasts(
    table, dm_user, dm_member, player_member, player_user, mk_item
):
    item = mk_item()

    async def scenario():
        dm, start = await join(dm_user, table.pk)
        player, _ = await join(player_user, table.pk)
        await player.request("item.grab", {"item_id": str(item.pk)})
        move = {"item_id": str(item.pk), "x": 6, "y": 7, "base_version": 1}
        ack = await player.request("item.move", move)
        seen = await dm.next_of("item.updated")
        released = await dm.next_of("item.released")
        await close_all(dm, player)
        return start["seq"], ack, seen, released

    start, ack, seen, released = run(scenario())
    assert ack["type"] == "ack" and ack["payload"]["seq"] == start + 1
    assert (ack["payload"]["item"]["x"], ack["payload"]["item"]["version"]) == (6, 2)
    assert seen["seq"] == start + 1 and seen["payload"]["item"]["y"] == 7
    assert released["payload"]["item_id"] == str(item.pk)
    assert cache.get(f"lease:{table.pk}:{item.pk}") is None


def test_move_with_stale_version_returns_current_state(
    table, dm_member, player_member, player_user, mk_item
):
    item = mk_item()
    items.move_item(dm_member, item.pk, 3, 3, 1)

    async def scenario():
        player, _ = await join(player_user, table.pk)
        move = {"item_id": str(item.pk), "x": 6, "y": 7, "base_version": 1}
        reply = await player.request("item.move", move)
        await player.disconnect()
        return reply

    reply = run(scenario())
    assert reply["payload"]["code"] == "stale_version"
    assert reply["payload"]["detail"]["current"]["version"] == 2


def test_move_out_of_bounds_is_refused(table, dm_member, player_member, player_user, mk_item):
    item = mk_item()

    async def scenario():
        player, _ = await join(player_user, table.pk)
        move = {"item_id": str(item.pk), "x": 999, "y": 1, "base_version": 1}
        reply = await player.request("item.move", move)
        await player.disconnect()
        return reply

    assert run(scenario())["payload"]["code"] == "out_of_bounds"


# --- Cenários de conflito (§7.4) -------------------------------------------------------------


def test_c1_first_grab_wins(table, dm_member, player_member, player_user, player2, mk_item):
    item = mk_item()
    ana_user, ana_member = player2

    async def scenario():
        ana, _ = await join(ana_user, table.pk)
        player, _ = await join(player_user, table.pk)
        first = await ana.request("item.grab", {"item_id": str(item.pk)})
        second = await player.request("item.grab", {"item_id": str(item.pk)})
        move = {"item_id": str(item.pk), "x": 5, "y": 5, "base_version": 1}
        sneaky = await player.request("item.move", move)
        await close_all(ana, player)
        return first, second, sneaky

    first, second, sneaky = run(scenario())
    assert first["type"] == "ack"
    assert second["payload"]["code"] == "item_locked"
    assert second["payload"]["detail"] == {"by": str(ana_member.pk), "by_name": "Ana"}
    assert second["payload"]["message"] == "Ana está movendo este item."
    assert sneaky["payload"]["code"] == "item_locked"  # nem o movimento direto passa
    item.refresh_from_db()
    assert item.version == 1


def test_c1_lease_also_blocks_http_move(
    client, login, table, dm_member, player_member, player_user, player2, mk_item
):
    item = mk_item()
    ana_user, _ = player2

    http = login(player_user)

    def http_move():
        return http.post(
            f"/mesas/{table.pk}/api/itens/{item.pk}/mover/",
            data=json.dumps({"x": 5, "y": 5, "base_version": 1}),
            content_type="application/json",
        )

    async def scenario():
        ana, _ = await join(ana_user, table.pk)
        await ana.request("item.grab", {"item_id": str(item.pk)})
        response = await db(http_move)()
        await ana.disconnect()
        return response

    response = run(scenario())
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "item_locked"


def test_c2_dm_takes_lease_and_player_move_fails(
    table, dm_user, dm_member, player_member, player_user, mk_item
):
    item = mk_item()

    async def scenario():
        player, _ = await join(player_user, table.pk)
        dm, _ = await join(dm_user, table.pk)
        await player.request("item.grab", {"item_id": str(item.pk)})
        taken = await dm.request("item.grab", {"item_id": str(item.pk)})
        notice = await player.next_of("item.grabbed")
        await dm.request("item.move", {"item_id": str(item.pk), "x": 8, "y": 8, "base_version": 1})
        late = await player.request(
            "item.move", {"item_id": str(item.pk), "x": 4, "y": 4, "base_version": 1}
        )
        await close_all(dm, player)
        return taken, notice, late

    taken, notice, late = run(scenario())
    assert taken["type"] == "ack"
    assert notice["payload"]["by"] == str(dm_member.pk)
    assert notice["payload"]["taken_from"] == str(player_member.pk)
    assert late["payload"]["code"] in ("stale_version", "item_locked")
    item.refresh_from_db()
    assert (float(item.x), item.version) == (8, 2)


def test_c3_item_deleted_during_drag(table, dm_member, player_member, player_user, mk_item):
    item = mk_item()

    async def scenario():
        player, _ = await join(player_user, table.pk)
        await player.request("item.grab", {"item_id": str(item.pk)})
        await db(items.delete_item)(dm_member, item.pk)
        gone = await player.next_of("item.deleted")
        late = await player.request(
            "item.move", {"item_id": str(item.pk), "x": 4, "y": 4, "base_version": 1}
        )
        await player.disconnect()
        return gone, late

    gone, late = run(scenario())
    assert gone["payload"]["item_id"] == str(item.pk)
    assert late["payload"]["code"] == "item_not_found"


def test_c4_item_locked_during_drag(table, dm_member, player_member, player_user, mk_item):
    item = mk_item()

    async def scenario():
        player, _ = await join(player_user, table.pk)
        await player.request("item.grab", {"item_id": str(item.pk)})
        await db(items.update_item)(dm_member, item.pk, 1, {"locked": True})
        updated = await player.next_of("item.updated")
        late = await player.request(
            "item.move", {"item_id": str(item.pk), "x": 4, "y": 4, "base_version": 2}
        )
        await player.disconnect()
        return updated, late

    updated, late = run(scenario())
    assert updated["payload"]["item"]["locked"] is True
    assert late["payload"]["code"] == "forbidden"


def test_c5_moves_on_different_items_both_apply_in_seq_order(
    table, dm_user, dm_member, player_member, player_user, mk_item
):
    a, b = mk_item(name="A"), mk_item(name="B", x=5)

    async def scenario():
        dm, start = await join(dm_user, table.pk)
        player, _ = await join(player_user, table.pk)
        moves = [
            dm.request("item.move", {"item_id": str(a.pk), "x": 1, "y": 1, "base_version": 1}),
            player.request("item.move", {"item_id": str(b.pk), "x": 7, "y": 7, "base_version": 1}),
        ]
        replies = await asyncio.gather(*moves)
        await close_all(dm, player)
        return start["seq"], replies

    start, replies = run(scenario())
    assert all(r["type"] == "ack" for r in replies)
    assert sorted(r["payload"]["seq"] for r in replies) == [start + 1, start + 2]


def test_c6_duplicate_command_is_applied_once(
    table, dm_member, player_member, player_user, mk_item
):
    item = mk_item()
    command_id = str(uuid.uuid4())
    move = {"item_id": str(item.pk), "x": 6, "y": 6, "base_version": 1}

    async def scenario():
        player, _ = await join(player_user, table.pk)
        first = await player.request("item.move", move, cmd_id=command_id)
        await player.disconnect()
        # Reconecta (nova conexão) e reenvia o mesmo id
        player, _ = await join(player_user, table.pk)
        again = await player.request("item.move", move, cmd_id=command_id)
        await player.disconnect()
        return first, again

    first, again = run(scenario())
    assert first == again and first["type"] == "ack"
    item.refresh_from_db()
    assert item.version == 2


# --- Presença e participantes ----------------------------------------------------------------


def test_presence_counts_two_tabs_as_one(table, dm_user, dm_member, player_member, player_user):
    me, dm_id = str(player_member.pk), str(dm_member.pk)
    online = db(presence.online_member_ids)

    async def scenario():
        dm, _ = await join(dm_user, table.pk)
        tab1, _ = await join(player_user, table.pk)
        tab2, _ = await join(player_user, table.pk)
        both_tabs = await online(table.pk)
        await tab1.disconnect()
        one_tab = await online(table.pk)
        await tab2.disconnect()
        no_tab = await online(table.pk)
        update = await dm.next_of("presence.update")
        while me in update["payload"]["online"]:  # pula os avisos anteriores
            update = await dm.next_of("presence.update")
        await dm.disconnect()
        return both_tabs, one_tab, no_tab, update

    both_tabs, one_tab, no_tab, update = run(scenario())
    assert both_tabs == one_tab == sorted([dm_id, me])
    assert no_tab == [dm_id]
    assert update["payload"]["online"] == [dm_id]


def test_removed_member_is_disconnected(table, dm_member, player_member, player_user):
    async def scenario():
        player, _ = await join(player_user, table.pk)
        await db(table_services.remove_member)(dm_member, player_member.pk)
        return await player.closed_code()

    assert run(scenario()) == 4403


def test_member_join_is_broadcast_with_seq(table, dm_user, dm_member, invite):
    newcomer = make_user("novo@example.com", "Novo")

    async def scenario():
        dm, start = await join(dm_user, table.pk)
        await db(table_services.join_with_code)(newcomer, invite.code)
        event = await dm.next_of("members.updated")
        await dm.disconnect()
        return start["seq"], event

    start, event = run(scenario())
    assert event["seq"] == start + 1
    assert "Novo" in [m["display_name"] for m in event["payload"]["members"]]


def test_table_deletion_closes_connections(table, dm_member, player_member, player_user):
    async def scenario():
        player, _ = await join(player_user, table.pk)
        await db(table_services.delete_table)(dm_member, table.name)
        closed = await player.next_of("table.closed")
        return closed, await player.closed_code()

    closed, code = run(scenario())
    assert closed["type"] == "table.closed"
    assert code == 4404


# --- Robustez do protocolo -------------------------------------------------------------------


def test_malformed_messages_get_errors_and_connection_survives(table, dm_user, dm_member, mk_item):
    item = mk_item()

    async def scenario():
        dm, _ = await join(dm_user, table.pk)
        replies = []
        for bad in [
            {"type": "item.drag"},
            {"type": "item.grab", "payload": {"item_id": "nao-e-uuid"}},
            {"type": "item.move", "payload": {"item_id": str(item.pk), "x": "a", "y": 1}},
            {"type": "item.move", "payload": {"item_id": str(item.pk), "x": 1, "y": 1}},
            {"type": "nao.existe"},
            {"type": "ping", "payload": []},
        ]:
            await dm.send(bad)
            replies.append(await dm.next_of("error"))
        await dm.send({"v": 2, "type": "ping"})
        version = await dm.next_of("error")
        await dm.comm.send_to(text_data="não é json")
        not_json = await dm.next_of("error")
        await dm.comm.send_to(text_data=json.dumps({"type": "ping", "pad": "x" * 9000}))
        too_big = await dm.next_of("error")
        await dm.send(cmd("ping"))
        alive = await dm.next_of("pong")
        await dm.disconnect()
        return replies, version, not_json, too_big, alive

    replies, version, not_json, too_big, alive = run(scenario())
    assert {r["payload"]["code"] for r in replies} == {"invalid_message"}
    assert version["payload"]["code"] == "unsupported_version"
    assert not_json["payload"]["code"] == too_big["payload"]["code"] == "invalid_message"
    assert alive == {"type": "pong"}
    item.refresh_from_db()
    assert item.version == 1


def test_message_flood_closes_with_4429(table, dm_user, dm_member):
    async def scenario():
        dm, _ = await join(dm_user, table.pk)
        for _ in range(80):
            await dm.send({"type": "nao.existe"})
        return await dm.closed_code()

    assert run(scenario()) == 4429


# --- Convergência (RF-059) ---------------------------------------------------------------------


class SimClient:
    """Cliente simulado com a lógica do navegador: aplica eventos em ordem de `seq`, ignora
    repetidos e pede snapshot ao ver uma lacuna."""

    def __init__(self, client, snapshot):
        self.client = client
        self.gaps = 0
        self.load(snapshot)

    def load(self, snap):
        self.seq = snap["seq"]
        self.items = {i["id"]: i for i in snap["payload"]["items"]}

    async def pump(self):
        try:
            while True:
                msg = await self.client.recv(timeout=0.5)
                if self.handle(msg) == "gap":
                    self.gaps += 1
                    await self.client.send(cmd("sync.request"))
        except TimeoutError:
            pass

    def handle(self, msg):
        if msg["type"] == "state.snapshot":
            return self.load(msg)
        if "seq" not in msg or msg["seq"] <= self.seq:
            return None
        if msg["seq"] != self.seq + 1:
            return "gap"
        self.seq = msg["seq"]
        if msg["type"] == "item.updated":
            item = msg["payload"]["item"]
            self.items[item["id"]] = item
        elif msg["type"] == "item.deleted":
            self.items.pop(msg["payload"]["item_id"], None)
        return None

    def state(self):
        return {k: (v["x"], v["y"], v["version"]) for k, v in self.items.items()}


def _num(value):
    number = float(value)
    return int(number) if number.is_integer() else number


def test_convergence_with_concurrent_clients(
    table, dm_user, dm_member, player_member, player_user, player2, mk_item
):
    tokens = [mk_item(name=f"T{n}", x=n, y=n) for n in range(4)]
    ana_user, _ = player2

    async def actor(client, moves):
        for item, x, y in moves:
            current = await db(MapItem.objects.get)(pk=item.pk)
            payload = {"item_id": str(item.pk), "x": x, "y": y, "base_version": current.version}
            await client.request("item.move", payload)  # alguns perdem a corrida: stale_version

    async def scenario():
        sims = []
        for user in (dm_user, player_user, ana_user):
            client, snap = await join(user, table.pk)
            sims.append(SimClient(client, snap))
        plans = [
            [(tokens[i % 4], 10 + i, 1) for i in range(6)],
            [(tokens[(i + 1) % 4], 1, 10 + i) for i in range(6)],
            [(tokens[(i + 2) % 4], 12, 12 - i) for i in range(6)],
        ]
        await asyncio.gather(*(actor(c.client, p) for c, p in zip(sims, plans, strict=True)))
        await db(items.delete_item)(dm_member, tokens[3].pk)
        for sim in sims:
            await sim.pump()
        await close_all(*(sim.client for sim in sims))
        return sims

    sims = run(scenario())
    in_db = {
        str(i.pk): (_num(i.x), _num(i.y), i.version)
        for i in MapItem.objects.filter(map__table=table)
    }
    assert len(in_db) == 3
    for sim in sims:
        assert sim.state() == in_db
        assert sim.seq == current_seq(table)


# --- Caneta ------------------------------------------------------------------------------------


def test_pen_strokes_reach_others_persist_and_clear(
    table, dm_member, dm_user, player_member, player_user
):
    stroke = {"color": "#0090FF", "width": 0.1, "points": [[1, 1], [2.5, 3.004]]}

    async def scenario():
        dm, _ = await join(dm_user, table.pk)
        player, _ = await join(player_user, table.pk)
        bad = await player.request("draw.add", {**stroke, "width": 9})
        mine = await player.request("draw.add", stroke)
        seen = await dm.next_of("draw.added")
        await dm.request("draw.add", stroke)
        extra, snap = await join(player_user, table.pk)
        denied = await player.request("draw.clear", {"all": True})
        await player.request("draw.clear", {})
        cleared = await dm.next_of("draw.cleared")
        extra2, after = await join(dm_user, table.pk)
        await dm.request("draw.clear", {"all": True})
        extra3, empty = await join(dm_user, table.pk)
        await close_all(dm, player, extra, extra2, extra3)
        return bad, mine, seen, snap, denied, cleared, after, empty

    bad, mine, seen, snap, denied, cleared, after, empty = run(scenario())
    assert bad["type"] == "error"
    added = mine["payload"]["stroke"]
    assert added["by"] == str(player_member.pk)
    assert added["color"] == "#0090ff"
    assert added["points"] == [[1, 1], [2.5, 3.0]]
    assert seen["payload"]["stroke"] == added
    assert len(snap["payload"]["drawings"]) == 2
    assert denied["payload"]["code"] == "forbidden"
    assert cleared["payload"] == {"by": str(player_member.pk)}
    assert [s["by"] for s in after["payload"]["drawings"]] == [str(dm_member.pk)]
    assert empty["payload"]["drawings"] == []


def test_pen_live_stroke_reaches_others_without_storing(table, dm_user, player_member, player_user):
    async def scenario():
        dm, _ = await join(dm_user, table.pk)
        player, _ = await join(player_user, table.pk)
        live = {"start": True, "color": "#e5484d", "width": 0.05, "points": [[1, 1], [1.5, 1]]}
        await player.send(cmd("draw.live", live))
        seen = await dm.next_of("draw.live")
        await player.send(cmd("draw.live", {"cancel": True}))
        cancel = await dm.next_of("draw.live")
        echoed = not await player.quiet("draw.live")
        late, snap = await join(dm_user, table.pk)
        await close_all(dm, player, late)
        return seen, cancel, echoed, snap

    seen, cancel, echoed, snap = run(scenario())
    assert seen["payload"] == {
        "by": str(player_member.pk),
        "start": True,
        "color": "#e5484d",
        "width": 0.05,
        "points": [[1, 1], [1.5, 1]],
    }
    assert cancel["payload"] == {"by": str(player_member.pk), "cancel": True}
    assert not echoed
    assert snap["payload"]["drawings"] == []
