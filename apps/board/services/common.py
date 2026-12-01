from django.db import transaction
from django.db.models import F

from apps.tables.models import Table

from ..models import Map
from .errors import BoardError

MAX_MAPS_PER_TABLE = 20
MAX_ITEMS_PER_MAP = 300


def lock_table(table_id) -> Table:
    """Trava a linha da mesa: serializa todas as alterações de estado dela (§7.4)."""
    return Table.objects.select_for_update().get(pk=table_id)


def bump_seq(table_id) -> int:
    """Incrementa e devolve o `seq` da mesa. Deve ser chamado dentro de transaction.atomic()."""
    Table.objects.filter(pk=table_id).update(seq=F("seq") + 1)
    return Table.objects.values_list("seq", flat=True).get(pk=table_id)


def get_active_map(table_id) -> Map:
    try:
        return Map.objects.get(table_id=table_id, is_active=True)
    except Map.DoesNotExist:
        raise BoardError("not_found", "A mesa não tem mapa ativo.") from None


atomic = transaction.atomic
