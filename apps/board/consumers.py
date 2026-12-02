"""WebSocket da mesa: o servidor empurra as mudanças; as ações do cliente seguem por HTTP."""

import math
import time
import uuid

from channels.db import database_sync_to_async
from channels.generic.websocket import AsyncJsonWebsocketConsumer

from apps.tables.services import get_active_member

from . import permissions
from .models import MapItem
from .realtime import group_name
from .services.snapshot import serialize_item, serialize_map

DRAG_CACHE_SECONDS = 2.0  # a permissão do arrasto é relida do banco a cada 2 s, não a cada passo
DRAG_MIN_INTERVAL = 0.02  # descarta mensagens mais rápidas que 50 por segundo


class BoardConsumer(AsyncJsonWebsocketConsumer):
    group = None
    is_dm = False

    async def connect(self):
        user = self.scope["user"]
        if not user.is_authenticated:
            return await self.close(code=4401)
        self.table_id = str(self.scope["url_route"]["kwargs"]["table_id"])
        member = await self._member()
        if member is None:
            return await self.close(code=4404)  # quem não participa não descobre se a mesa existe
        self.is_dm = member.is_dm
        self._drag_ok = {}  # id do item -> (validade, visível_aos_jogadores)
        self._last_drag = 0.0
        self.group = group_name(self.table_id)
        await self.channel_layer.group_add(self.group, self.channel_name)
        await self.accept()

    async def disconnect(self, code):
        if self.group:
            await self.channel_layer.group_discard(self.group, self.channel_name)

    async def receive_json(self, content, **kwargs):
        kind = content.get("type")
        if kind == "ping":
            await self.send_json({"type": "pong"})
        elif kind in ("drag", "drag_end"):
            await self._relay_drag(kind, content)

    async def _relay_drag(self, kind, content):
        """Posição provisória durante o arrasto: não vai ao banco, só é repassada aos demais.
        A posição final continua entrando pelo HTTP (validada e persistida)."""
        try:
            item_id = str(uuid.UUID(str(content.get("id"))))
            x = y = 0.0
            if kind == "drag":
                x, y = float(content["x"]), float(content["y"])
                if not (math.isfinite(x) and math.isfinite(y) and abs(x) < 1000 and abs(y) < 1000):
                    return
        except (KeyError, TypeError, ValueError):
            return
        now = time.monotonic()
        if kind == "drag":
            if now - self._last_drag < DRAG_MIN_INTERVAL:
                return
            self._last_drag = now
        cached = self._drag_ok.get(item_id)
        if cached is None or cached[0] < now:
            if kind == "drag_end":
                return
            visible = await self._drag_visibility(item_id)
            if visible is None:  # não pode mexer neste item (travado, inexistente, sem acesso)
                self._drag_ok.pop(item_id, None)
                return
            if len(self._drag_ok) > 64:
                self._drag_ok.clear()
            cached = self._drag_ok[item_id] = (now + DRAG_CACHE_SECONDS, visible)
        await self.channel_layer.group_send(
            self.group,
            {
                "type": "board.drag",
                "kind": kind,
                "id": item_id,
                "x": x,
                "y": y,
                "visible": cached[1],
                "by": self.channel_name,
            },
        )

    @database_sync_to_async
    def _drag_visibility(self, item_id):
        member = get_active_member(self.scope["user"], self.table_id)
        if member is None:
            return None
        item = (
            MapItem.objects.select_related("map")
            .filter(pk=item_id, map__table_id=self.table_id, map__is_active=True)
            .first()
        )
        if item is None or not permissions.can_move_item(member, item):
            return None
        return item.visible_to_players

    async def board_drag(self, event):
        if event["by"] == self.channel_name:
            return  # quem arrasta já vê o próprio movimento
        if not event["visible"] and not self.is_dm:
            return  # item oculto: jogadores não recebem nem o movimento
        message = {"type": event["kind"], "id": event["id"]}
        if event["kind"] == "drag":
            message.update(x=event["x"], y=event["y"])
        await self.send_json(message)

    @database_sync_to_async
    def _member(self):
        return get_active_member(self.scope["user"], self.table_id)

    @database_sync_to_async
    def _item_payload(self, item_id):
        # Reautoriza a cada evento: quem saiu da mesa ou não vê o item não recebe nada.
        member = get_active_member(self.scope["user"], self.table_id)
        if member is None:
            return "gone"
        item = (
            MapItem.objects.select_related("map", "asset")
            .prefetch_related("controls")
            .filter(pk=item_id, map__table_id=self.table_id, map__is_active=True)
            .first()
        )
        if item is None or not permissions.can_view_item(member, item):
            return None
        return {
            "type": "item",
            "item": serialize_item(item, member),
            "map": serialize_map(item.map),
        }

    async def board_event(self, event):
        data = event["data"]
        if data["kind"] == "item":
            payload = await self._item_payload(data["id"])
            if payload == "gone":
                return await self.close(code=4404)
            await self.send_json(payload or {"type": "removed", "id": data["id"]})
        elif data["kind"] == "removed":
            await self.send_json({"type": "removed", "id": data["id"]})
        elif data["kind"] == "reload":
            await self.send_json({"type": "reload"})
