"""*Lease* de arrasto (trava suave, §7.4 item 4).

Antes de arrastar, o cliente pede o *lease* do item. Só quem o detém pode transmitir o arrasto
e confirmar o movimento; os outros recebem `item_locked`. O mestre pode tomá-lo. O *lease*
expira sozinho em 10 s (renovado durante o arrasto), então uma aba que caiu não trava o item.

Fica no cache do Django: Redis em produção (compartilhado entre processos), memória local no
desenvolvimento. `cache.add` é o equivalente a `SET NX EX`.
"""

from django.core.cache import cache

LEASE_SECONDS = 10


def _key(table_id, item_id) -> str:
    return f"lease:{table_id}:{item_id}"


def holder(table_id, item_id) -> str | None:
    """Id do participante que detém o *lease*, ou None."""
    return cache.get(_key(table_id, item_id))


def grab(table_id, item_id, member_id, *, force=False) -> tuple[bool, str | None]:
    """Tenta pegar o *lease*. Devolve (conseguiu, quem_detinha_antes_ou_detém_agora).

    - livre: pega; devolve (True, None)
    - já é meu: renova; devolve (True, None)
    - de outro e `force` (mestre): toma; devolve (True, anterior)
    - de outro: devolve (False, quem_detém)
    """
    key, me = _key(table_id, item_id), str(member_id)
    if cache.add(key, me, LEASE_SECONDS):
        return True, None
    current = cache.get(key)
    if current is None:  # expirou entre o add e o get
        cache.set(key, me, LEASE_SECONDS)
        return True, None
    if current == me:
        cache.touch(key, LEASE_SECONDS)
        return True, None
    if force:
        cache.set(key, me, LEASE_SECONDS)
        return True, current
    return False, current


def renew(table_id, item_id, member_id) -> bool:
    """Renova o *lease* se ainda for de `member_id`. Devolve se ainda o detém."""
    key = _key(table_id, item_id)
    if cache.get(key) != str(member_id):
        return False
    cache.touch(key, LEASE_SECONDS)
    return True


def release(table_id, item_id, member_id) -> bool:
    """Solta o *lease* se for de `member_id`. Devolve se soltou."""
    key = _key(table_id, item_id)
    if cache.get(key) != str(member_id):
        return False
    cache.delete(key)
    return True


def clear(table_id, item_id) -> None:
    """Solta o *lease* de quem for (movimento confirmado pelo mestre, item excluído)."""
    cache.delete(_key(table_id, item_id))
