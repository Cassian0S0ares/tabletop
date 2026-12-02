"""Difusão em tempo real do tabuleiro (Channels).

Toda alteração persistente incrementa `Table.seq` na mesma transação e, DEPOIS do commit,
avisa o grupo da mesa com esse `seq` (RNF-R01/R02). Cada conexão WebSocket relê o alvo do banco
e o serializa para o SEU participante (visibilidade e permissões diferem por pessoa). Assim todo
participante recebe todo `seq`, sem lacunas, mesmo quando o item é oculto para ele (aí recebe
`item.deleted`).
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


def notify_item(table_id, item_id, seq: int) -> None:
    _after_commit(table_id, {"kind": "item", "id": str(item_id), "seq": seq})


def notify_removed(table_id, item_id, seq: int) -> None:
    _after_commit(table_id, {"kind": "removed", "id": str(item_id), "seq": seq})


def notify_reload(table_id, seq: int) -> None:
    """Mudança grande (mapas): cada conexão recebe um snapshot novo."""
    _after_commit(table_id, {"kind": "reload", "seq": seq})


def notify_members(table_id, seq: int) -> None:
    """Entrou, saiu, foi removido ou banido: quem perdeu o acesso tem a conexão fechada."""
    _after_commit(table_id, {"kind": "members", "seq": seq})


def notify_closed(table_id) -> None:
    """Mesa encerrada: todas as conexões recebem `table.closed` e são fechadas."""
    _after_commit(table_id, {"kind": "closed"})


def notify_area(table_id, area_id, seq: int) -> None:
    _after_commit(table_id, {"kind": "area", "id": str(area_id), "seq": seq})


def notify_area_removed(table_id, area_id, reason: str, seq: int) -> None:
    """`reason`: manual, expired, abandoned ou map_changed (§7.3)."""
    data = {"kind": "area_removed", "id": str(area_id), "reason": reason, "seq": seq}
    _after_commit(table_id, data)
