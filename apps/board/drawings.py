"""Desenhos à mão livre (caneta) sobre o mapa ativo.

Ficam no cache do Django (Redis em produção), por mapa, e somem sozinhos depois de
DRAW_TTL sem novos traços: são rabiscos de apoio, não parte do mapa.
"""

import math
import re
import uuid

from django.core.cache import cache

DRAW_TTL = 24 * 3600
MAX_STROKES = 300  # acima disso os traços mais antigos saem
MAX_POINTS = 400
WIDTHS = (0.05, 0.1, 0.2)  # espessura em quadrados
COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")


class InvalidStroke(Exception):
    pass


def _key(map_id) -> str:
    return f"draw:{map_id}"


def strokes(map_id) -> list[dict]:
    return cache.get(_key(map_id)) or []


def clean_stroke(payload) -> dict:
    """Valida o traço vindo do cliente e devolve só os campos aceitos."""
    color = payload.get("color")
    width = payload.get("width")
    points = payload.get("points")
    if not isinstance(color, str) or not COLOR_RE.match(color):
        raise InvalidStroke("Cor inválida.")
    if width not in WIDTHS:
        raise InvalidStroke("Espessura inválida.")
    if not isinstance(points, list) or not 1 <= len(points) <= MAX_POINTS:
        raise InvalidStroke("Traço inválido.")
    clean = []
    for p in points:
        if not (isinstance(p, list) and len(p) == 2):
            raise InvalidStroke("Ponto inválido.")
        for v in p:
            if isinstance(v, bool) or not isinstance(v, int | float) or not math.isfinite(v):
                raise InvalidStroke("Ponto inválido.")
            if abs(v) >= 1000:
                raise InvalidStroke("Ponto inválido.")
        clean.append([round(p[0], 2), round(p[1], 2)])
    return {"color": color.lower(), "width": width, "points": clean}


def add(map_id, member_id, stroke: dict) -> dict:
    # shortcut: ler-alterar-gravar sem trava; dois traços no mesmo instante podem perder um.
    # Trocar por lista Redis (RPUSH) se isso incomodar.
    stroke = {"id": uuid.uuid4().hex, "by": str(member_id), **stroke}
    current = strokes(map_id)[-(MAX_STROKES - 1) :]
    cache.set(_key(map_id), [*current, stroke], DRAW_TTL)
    return stroke


def clear(map_id, member_id=None) -> None:
    """Apaga tudo (`member_id` None) ou só os traços de um participante."""
    if member_id is None:
        cache.delete(_key(map_id))
        return
    kept = [s for s in strokes(map_id) if s["by"] != str(member_id)]
    cache.set(_key(map_id), kept, DRAW_TTL)
