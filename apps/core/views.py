import logging

from django.conf import settings
from django.db import connection
from django.http import JsonResponse

logger = logging.getLogger(__name__)


def _check_database() -> bool:
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
        return True
    except Exception:
        logger.exception("Falha na checagem do banco")
        return False


def _check_redis() -> bool | None:
    """None = Redis não configurado (camada em memória)."""
    if not settings.REDIS_URL:
        return None
    try:
        import redis

        return bool(redis.Redis.from_url(settings.REDIS_URL, socket_timeout=2).ping())
    except Exception:
        logger.exception("Falha na checagem do Redis")
        return False


def health(request):
    db_ok = _check_database()
    redis_ok = _check_redis()
    ok = db_ok and redis_ok is not False
    body = {
        "status": "ok" if ok else "falha",
        "banco": db_ok,
        "redis": "nao_configurado" if redis_ok is None else redis_ok,
    }
    return JsonResponse(body, status=200 if ok else 503)
