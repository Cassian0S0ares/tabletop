"""WebSocket da mesa: o servidor empurra as mudanças; as ações do cliente seguem por HTTP."""

from channels.db import database_sync_to_async
from channels.generic.websocket import AsyncJsonWebsocketConsumer

from apps.tables.services import get_active_member

from . import permissions
from .models import MapItem
from .realtime import group_name
from .services.snapshot import serialize_item, serialize_map


class BoardConsumer(AsyncJsonWebsocketConsumer):
    group = None

    async def connect(self):
        user = self.scope["user"]
        if not user.is_authenticated:
            return await self.close(code=4401)
        self.table_id = str(self.scope["url_route"]["kwargs"]["table_id"])
        if await self._member() is None:
            return await self.close(code=4404)  # quem não participa não descobre se a mesa existe
        self.group = group_name(self.table_id)
        await self.channel_layer.group_add(self.group, self.channel_name)
        await self.accept()

    async def disconnect(self, code):
        if self.group:
            await self.channel_layer.group_discard(self.group, self.channel_name)

    async def receive_json(self, content, **kwargs):
        if content.get("type") == "ping":
            await self.send_json({"type": "pong"})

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
