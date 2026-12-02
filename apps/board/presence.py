"""Presença: quem está com a mesa aberta agora (RF-058).

Uma linha de `Connection` por aba. O participante está online enquanto tiver ao menos uma
conexão recente; duas abas contam como uma pessoa, e ele só sai quando a última fecha.
"""

from datetime import timedelta

from django.utils import timezone

from .models import Connection

# O cliente manda ping a cada 25 s; três pings perdidos = a aba morreu sem avisar.
STALE_AFTER = timedelta(seconds=75)


def online_member_ids(table_id) -> list[str]:
    cutoff = timezone.now() - STALE_AFTER
    ids = (
        Connection.objects.filter(table_id=table_id, last_seen__gte=cutoff)
        .values_list("member_id", flat=True)
        .distinct()
    )
    return sorted(str(i) for i in ids)


def connect(table_id, member_id, channel_name) -> list[str]:
    now = timezone.now()
    # Limpa restos de abas que morreram sem desconectar (processo reiniciado, por exemplo).
    Connection.objects.filter(table_id=table_id, last_seen__lt=now - STALE_AFTER * 4).delete()
    Connection.objects.update_or_create(
        channel_name=channel_name,
        defaults={"table_id": table_id, "member_id": member_id, "last_seen": now},
    )
    return online_member_ids(table_id)


def touch(channel_name) -> None:
    Connection.objects.filter(channel_name=channel_name).update(last_seen=timezone.now())


def disconnect(table_id, channel_name) -> list[str]:
    Connection.objects.filter(channel_name=channel_name).delete()
    return online_member_ids(table_id)
