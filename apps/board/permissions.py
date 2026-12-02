"""Política de autorização do tabuleiro (matriz da §2.3 da especificação).

Funções puras sobre (membro, item/asset): servem a HTTP agora e aos consumers WebSocket na
Fase 3. Quem chama deve passar objetos já lidos do banco dentro da transação.
"""

from apps.tables.models import TableMember

from .models import Asset, MapItem


def _active(member: TableMember | None) -> bool:
    return member is not None and member.is_active


def controls_item(member: TableMember, item: MapItem, controller_ids: set | None = None) -> bool:
    if not _active(member):
        return False
    if member.is_dm:
        return True
    if controller_ids is None:
        controller_ids = set(item.controls.values_list("member_id", flat=True))
    return member.pk in controller_ids


def can_view_item(member: TableMember, item: MapItem) -> bool:
    return _active(member) and (member.is_dm or item.visible_to_players)


def can_adjust_item(member: TableMember, item: MapItem) -> bool:
    """Modelo de confiança da mesa: qualquer participante ativo pode mover, redimensionar,
    girar, trocar de camada e travar/destravar qualquer item que enxerga. Criar, excluir e
    editar nome/imagem/visibilidade/controle continua sendo só do mestre."""
    return can_view_item(member, item)


def can_move_item(member: TableMember, item: MapItem, controller_ids: set | None = None) -> bool:
    """Mover/redimensionar/girar. Item travado só o mestre mexe (qualquer um pode destravar)."""
    if not can_adjust_item(member, item):
        return False
    return member.is_dm or not item.locked


def can_set_item_image(
    member: TableMember, item: MapItem, controller_ids: set | None = None
) -> bool:
    if not _active(member):
        return False
    if member.is_dm:
        return True
    return (
        item.kind == MapItem.Kind.TOKEN
        and item.visible_to_players
        and not item.locked
        and controls_item(member, item, controller_ids)
    )


def can_manage_board(member: TableMember) -> bool:
    """Criar/editar/excluir itens e mapas, gerar convites, etc."""
    return _active(member) and member.is_dm


def can_delete_asset(member: TableMember, asset: Asset) -> bool:
    return _active(member) and (member.is_dm or asset.uploaded_by_id == member.pk)
