"""Comandos de áreas de efeito no WebSocket (§7.3, §7.3.1), usados pelo BoardConsumer.

  area.create      cria em preview (ack com a área; evento area.updated com seq a todos)
  area.update      em preview: efêmero, sem seq, até 15/s (area.updated com "transient": true);
                   confirmada: persistente, recalcula os atingidos e leva seq
  area.confirm     congela os atingidos e fixa a duração
  area.recalculate refaz a lista de atingidos
  area.remove      remove (manual)
  area.override    mestre inclui/exclui um token da lista de atingidos (RF-064)

O posicionamento em preview não grava a cada mensagem: a conexão guarda o estado atual, calcula
os atingidos com os tokens lidos no máximo uma vez por segundo e grava a cada 2 s (assim o
snapshot de quem chega fica atualizado e a área não é dada como abandonada).
"""

import asyncio
import time
import uuid

from channels.db import database_sync_to_async
from django.core.cache import cache

from apps.tables.services import get_active_member

from .models import AreaEffect
from .services import areas as area_services
from .services.errors import BoardError

TOKENS_TTL = 1.0  # tokens usados no cálculo do preview: relidos no máximo 1 vez por segundo
PERSIST_EVERY = 2.0  # preview gravado a cada 2 s enquanto se mexe
KEEPALIVE_EVERY = 10.0  # preview parado (pessoa escolhendo a duração) é renovado a cada 10 s:
# só um preview de conexão que morreu sem avisar chega aos 30 s de abandono
PREVIEW_MIN_INTERVAL = 1 / 30  # descarta atualizações acima de 30/s
SWEEP_EVERY = 1.0  # expiração conferida a cada 1 s (RF-063: some em até 2 s do prazo)


class InvalidArea(Exception):
    pass


def _area_id(payload) -> str:
    try:
        return str(uuid.UUID(str(payload["area_id"])))
    except (KeyError, TypeError, ValueError):
        raise InvalidArea("area_id inválido.") from None


class AreaCommandsMixin:
    """Precisa de: table_id, member_id, is_dm, scope, channel_name, _broadcast, _ack, _error,
    _idempotent, send_json (definidos no BoardConsumer)."""

    def _init_areas(self, has_areas: bool):
        self._previews = {}  # area_id -> {"area": AreaEffect, "persisted": instante, "dirty": bool}
        self._tokens = (0.0, [], set())  # (lido_em, tokens, ids visíveis)
        self._has_areas = has_areas
        self._last_preview = 0.0
        self._sweeper = asyncio.create_task(self._sweep_loop())

    async def _close_areas(self):
        if getattr(self, "_sweeper", None):
            self._sweeper.cancel()
        mine = list(getattr(self, "_previews", {}))
        if mine:
            await self._db(self._abandon)(mine)

    def _area_handlers(self):
        return {
            "area.create": self._on_area_create,
            "area.update": self._on_area_update,
            "area.confirm": self._on_area_confirm,
            "area.recalculate": self._on_area_recalculate,
            "area.remove": self._on_area_remove,
            "area.override": self._on_area_override,
        }

    @staticmethod
    def _db(fn):
        return database_sync_to_async(fn)

    # --- Varredura de expiração ----------------------------------------------------------------

    async def _sweep_loop(self):
        while True:
            await asyncio.sleep(SWEEP_EVERY)
            for area_id, entry in list(self._previews.items()):
                if time.monotonic() - entry["persisted"] > KEEPALIVE_EVERY:
                    await self._persist(area_id, entry, force=True)
            if not self._has_areas:
                continue
            # Uma varredura por mesa por segundo, mesmo com várias conexões e processos
            if not await self._db(cache.add)(f"sweep:{self.table_id}", 1, SWEEP_EVERY):
                continue
            try:
                self._has_areas = await self._db(area_services.expire_areas)(self.table_id)
            except Exception:  # noqa: BLE001 — a varredura tenta de novo no próximo segundo
                pass

    # --- Comandos ------------------------------------------------------------------------------

    async def _run_area(self, cmd_id, fn):
        """Executa um comando de área (com idempotência pelo id) e responde ack/erro."""

        def call():
            member = get_active_member(self.scope["user"], self.table_id)
            if member is None:
                return self._error_body("forbidden", "Sem acesso a esta mesa.")
            try:
                return {"type": "ack", "payload": fn(member)}
            except BoardError as exc:
                code = "invalid_message" if exc.code == "invalid_value" else exc.code  # §7.5
                return self._error_body(code, exc.message, exc.detail)

        reply = await self._idempotent(cmd_id, call)
        await self.send_json({**reply, "reply_to": cmd_id})
        return reply

    async def _on_area_create(self, cmd_id, payload):
        def create(member):
            area, seq = area_services.create_area(member, payload)
            return {"seq": seq, "area": area_services.serialize_area(area, member)}

        reply = await self._run_area(cmd_id, create)
        if reply["type"] == "ack":
            self._has_areas = True
            area_id = reply["payload"]["area"]["id"]
            entry = await self._db(self._load_preview)(area_id)
            if entry is not None:
                self._previews[area_id] = entry  # passa a ser mantido vivo por esta conexão

    async def _on_area_update(self, cmd_id, payload):
        area_id = _area_id(payload)
        changes = payload.get("changes")
        if not isinstance(changes, dict):
            raise InvalidArea("changes inválido.")
        entry = self._previews.get(area_id)
        if entry is None:
            entry = await self._db(self._load_preview)(area_id)
        if entry is None:  # confirmada (ou não existe): alteração persistente, com seq
            base_version = payload.get("base_version")

            def update(member):
                area, seq = area_services.update_area(member, area_id, base_version, changes)
                return {"seq": seq, "area": area_services.serialize_area(area, member)}

            return await self._run_area(cmd_id, update)
        now = time.monotonic()
        if now - self._last_preview < PREVIEW_MIN_INTERVAL:
            return
        self._last_preview = now
        await self._preview(cmd_id, area_id, entry, changes)

    async def _preview(self, cmd_id, area_id, entry, changes):
        """Posicionamento em preview: calcula e difunde sem gravar (§7.3.1)."""
        tokens, visible = await self._preview_tokens(entry["area"].map_id)
        try:
            result = area_services.preview_payload(entry["member"], entry["area"], changes, tokens)
        except BoardError as exc:
            return await self._error(cmd_id, exc.code, exc.message, exc.detail)
        area = entry["area"]
        for key, value in result["params"].items():
            setattr(area, key, value)
        area.affected_token_ids = result["affected"]
        self._previews[area_id] = entry
        entry["dirty"] = True
        base = {
            **area_services.serialize_area(area, entry["member"], visible),
            "affected_token_ids": result["affected"],
        }
        players = {**base, "affected_token_ids": [i for i in result["affected"] if i in visible]}
        players["can_edit"] = False
        dm_view = {**base, "can_edit": True}
        await self._broadcast_area(dm_view, players)
        if cmd_id:
            await self._ack(cmd_id, {"area_id": area_id})
        if time.monotonic() - entry["persisted"] > PERSIST_EVERY:
            await self._persist(area_id, entry)

    async def _persist(self, area_id, entry, force=False):
        entry["persisted"] = time.monotonic()
        if not entry.get("dirty") and not force:
            return
        entry["dirty"] = False
        params = area_services.params_of(entry["area"])
        try:
            await self._db(self._persist_sync)(area_id, params)
        except BoardError:
            self._previews.pop(area_id, None)  # removida, confirmada ou sem permissão

    async def _on_area_confirm(self, cmd_id, payload):
        area_id = _area_id(payload)
        ttl = payload.get("ttl_seconds")
        entry = self._previews.pop(area_id, None)
        changes = (
            area_services.serialize_params(area_services.params_of(entry["area"]))
            if entry
            else None
        )

        def confirm(member):
            area, seq = area_services.confirm_area(member, area_id, ttl, changes)
            return {"seq": seq, "area": area_services.serialize_area(area, member)}

        reply = await self._run_area(cmd_id, confirm)
        if reply["type"] == "error" and entry is not None:
            self._previews[area_id] = entry  # continua posicionando

    async def _on_area_recalculate(self, cmd_id, payload):
        area_id = _area_id(payload)

        def recalc(member):
            area, seq = area_services.recalculate_area(member, area_id)
            return {"seq": seq, "area": area_services.serialize_area(area, member)}

        await self._run_area(cmd_id, recalc)

    async def _on_area_override(self, cmd_id, payload):
        area_id = _area_id(payload)
        token_id = payload.get("token_id")
        try:
            token_id = str(uuid.UUID(str(token_id)))
        except ValueError:
            raise InvalidArea("token_id inválido.") from None
        hit = payload.get("hit")

        def override(member):
            area, seq = area_services.override_token(member, area_id, token_id, hit)
            return {"seq": seq, "area": area_services.serialize_area(area, member)}

        await self._run_area(cmd_id, override)

    async def _on_area_remove(self, cmd_id, payload):
        area_id = _area_id(payload)
        self._previews.pop(area_id, None)
        await self._run_area(
            cmd_id, lambda member: {"seq": area_services.remove_area(member, area_id)}
        )

    # --- Banco (em thread) -----------------------------------------------------------------------

    def _load_preview(self, area_id):
        member = get_active_member(self.scope["user"], self.table_id)
        if member is None:
            return None
        try:
            area = area_services.load_area(member, area_id, for_update=False)
        except BoardError:
            return None
        if area.status != AreaEffect.Status.PREVIEW:
            return None
        return {"area": area, "member": member, "persisted": time.monotonic(), "dirty": False}

    def _persist_sync(self, area_id, params):
        member = get_active_member(self.scope["user"], self.table_id)
        if member is None:
            raise BoardError("forbidden")
        area_services.persist_preview(member, area_id, params)

    def _abandon(self, area_ids):
        member = get_active_member(self.scope["user"], self.table_id)
        if member is not None:
            area_services.abandon_previews(member, area_ids)

    async def _preview_tokens(self, map_id):
        read_at, tokens, visible = self._tokens
        if time.monotonic() - read_at > TOKENS_TTL:
            tokens = await self._db(area_services.map_tokens)(map_id)
            visible = {pk for pk, *_rest, vis in tokens if vis}
            self._tokens = (time.monotonic(), tokens, visible)
        return tokens, visible

    @database_sync_to_async
    def _area_payload(self, area_id):
        member = get_active_member(self.scope["user"], self.table_id)
        if member is None:
            return "gone"
        area = (
            AreaEffect.objects.select_related("map")
            .filter(area_services.live_q(), pk=area_id, map__table_id=self.table_id)
            .first()
        )
        if area is None or not area.map.is_active:
            return None
        return area_services.serialize_area(area, member)

    # --- Saída ---------------------------------------------------------------------------------

    async def _broadcast_area(self, dm_view, players_view):
        message = {"type": "area.updated", "transient": True, "payload": {"area": dm_view}}
        player_message = {**message, "payload": {"area": players_view}}
        await self.channel_layer.group_send(
            self.group,
            {
                "type": "board.ephemeral",
                "message": message,
                "player_message": player_message,
                "visible": True,
                "exclude": None,
            },
        )

    async def _area_event(self, data):
        seq = data.get("seq")
        self._has_areas = True
        if data["kind"] == "area":
            area = await self._area_payload(data["id"])
            if area == "gone":
                return await self.close(code=4403)
            if area is None:
                message = {
                    "type": "area.removed",
                    "seq": seq,
                    "payload": {"area_id": data["id"], "reason": "manual"},
                }
            else:
                message = {"type": "area.updated", "seq": seq, "payload": {"area": area}}
        else:  # area_removed
            self._previews.pop(data["id"], None)
            message = {
                "type": "area.removed",
                "seq": seq,
                "payload": {"area_id": data["id"], "reason": data["reason"]},
            }
        await self.send_json(message)
