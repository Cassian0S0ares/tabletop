"""Difusão em tempo real do tabuleiro (Channels).

As mutações continuam entrando pelo HTTP (validadas em services/). Depois que a transação
confirma, avisamos o grupo da mesa; cada conexão WebSocket relê o item do banco e o serializa
para o SEU participante (visibilidade e permissões diferem por pessoa).
"""

from asgiref.sync import async_to_sync
from channels.layers import get_channel_layer
from django.db import transaction


def group_name(table_id) -> str:
    return f"board.{table_id}"


def _send(table_id, data: dict) -> None:
    layer = get_channel_layer()
    if layer is None:
        return
    async_to_sync(layer.group_send)(group_name(table_id), {"type": "board.event", "data": data})


def _after_commit(table_id, data: dict) -> None:
    transaction.on_commit(lambda: _send(table_id, data))


def notify_item(table_id, item_id) -> None:
    _after_commit(table_id, {"kind": "item", "id": str(item_id)})


def notify_removed(table_id, item_id) -> None:
    _after_commit(table_id, {"kind": "removed", "id": str(item_id)})


def notify_reload(table_id) -> None:
    """Mudança grande (troca/edição de mapa): cada cliente busca o estado completo."""
    _after_commit(table_id, {"kind": "reload"})
