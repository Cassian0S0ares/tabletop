"""Geometria das áreas de efeito (§3.7.3 a §3.7.5). Funções puras, sem banco.

Unidade: 1 quadrado. Origem do mapa no canto superior esquerdo, x para a direita, y para baixo.
Direção em graus, 0° = leste, crescendo no sentido horário (porque y aponta para baixo): o vetor
da direção é (cos θ, sin θ) já nas coordenadas do mapa.

Regra de "atingido" (`center`): um token é atingido se o CENTRO de pelo menos um dos quadrados
que ele ocupa estiver dentro da forma, com a fronteira incluída (tolerância 1e-9).
"""

import math
from dataclasses import dataclass

EPS = 1e-9
SHAPES = ("sphere", "cylinder", "cube", "cone", "line")


@dataclass(frozen=True)
class Shape:
    shape: str
    ox: float
    oy: float
    direction_deg: float = 0
    size: float = 1
    width: float | None = None

    def axes(self, px: float, py: float) -> tuple[float, float]:
        """Ponto no referencial da área: t ao longo da direção, s perpendicular."""
        rad = math.radians(self.direction_deg)
        dx, dy = px - self.ox, py - self.oy
        cos, sin = math.cos(rad), math.sin(rad)
        return dx * cos + dy * sin, -dx * sin + dy * cos

    def contains(self, px: float, py: float) -> bool:
        if self.shape in ("sphere", "cylinder"):
            return (px - self.ox) ** 2 + (py - self.oy) ** 2 <= self.size**2 + EPS
        t, s = self.axes(px, py)
        if t < -EPS or t > self.size + EPS:
            return False
        if self.shape == "cone":
            half = t / 2  # largura na ponta = comprimento
        elif self.shape == "line":
            half = (self.width or 1) / 2
        elif self.shape == "cube":
            half = self.size / 2  # a origem fica no meio de uma face
        else:
            raise ValueError(f"forma desconhecida: {self.shape}")
        return abs(s) <= half + EPS


def covered_squares(shape: Shape, cols: int, rows: int) -> set[tuple[int, int]]:
    """Quadrados (coluna, linha) do mapa cujo centro está dentro da forma."""
    return {(c, r) for c in range(cols) for r in range(rows) if shape.contains(c + 0.5, r + 0.5)}


def token_squares(x: float, y: float, side: int):
    """Centros dos quadrados que um token de `side`×`side` ocupa (posição pode ser fracionária,
    quando o token foi solto fora da grade)."""
    for i in range(side):
        for j in range(side):
            yield x + i + 0.5, y + j + 0.5


def token_hit(shape: Shape, x: float, y: float, side: int) -> bool:
    return any(shape.contains(cx, cy) for cx, cy in token_squares(x, y, side))
