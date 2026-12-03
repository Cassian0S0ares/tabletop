"""Geometria das áreas de efeito (§3.7.3 a §3.7.5). Funções puras, sem banco.

Unidade: 1 quadrado. Origem do mapa no canto superior esquerdo, x para a direita, y para baixo.
Direção em graus, 0° = leste, crescendo no sentido horário (porque y aponta para baixo): o vetor
da direção é (cos θ, sin θ) já nas coordenadas do mapa.

Regra de "atingido" (`center`): um token é atingido se o CENTRO de pelo menos um dos quadrados
que ele ocupa estiver dentro da forma, com a fronteira incluída (tolerância 1e-9).

Alternativa `any_part` (por área): atingido se a forma se sobrepõe a qualquer parte do espaço do
token. Só encostar na borda não conta (sobreposição com área positiva); assim uma esfera de raio
4 com origem num vértice não pega os quadrados que ela apenas tangencia.
"""

import math
from dataclasses import dataclass

EPS = 1e-9
SHAPES = ("sphere", "cylinder", "cube", "cone", "line")
COVER_MODES = ("center", "any_part")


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

    def polygon(self) -> list[tuple[float, float]]:
        """Vértices (no mapa) de cone, cubo e linha."""
        rad = math.radians(self.direction_deg)
        cos, sin = math.cos(rad), math.sin(rad)

        def at(t, s):
            return self.ox + t * cos - s * sin, self.oy + t * sin + s * cos

        if self.shape == "cone":
            half = self.size / 2
            return [at(0, 0), at(self.size, -half), at(self.size, half)]
        half = (self.width or 1) / 2 if self.shape == "line" else self.size / 2
        return [at(0, -half), at(self.size, -half), at(self.size, half), at(0, half)]

    def overlaps_rect(self, x0: float, y0: float, x1: float, y1: float) -> bool:
        """A forma se sobrepõe (com área positiva) ao retângulo alinhado à grade?"""
        if self.shape in ("sphere", "cylinder"):
            nx = min(max(self.ox, x0), x1)  # ponto do retângulo mais perto do centro
            ny = min(max(self.oy, y0), y1)
            return (nx - self.ox) ** 2 + (ny - self.oy) ** 2 < self.size**2 - EPS
        # Eixos separadores (SAT): os do retângulo e as normais das arestas do polígono
        poly = self.polygon()
        rect = [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
        axes = [(1.0, 0.0), (0.0, 1.0)]
        for (ax, ay), (bx, by) in zip(poly, poly[1:] + poly[:1], strict=True):
            axes.append((-(by - ay), bx - ax))
        for nx, ny in axes:
            p = [px * nx + py * ny for px, py in poly]
            r = [px * nx + py * ny for px, py in rect]
            length = math.hypot(nx, ny) or 1
            if min(max(p), max(r)) - max(min(p), min(r)) <= EPS * length:
                return False  # separados (ou só se tocam) neste eixo
        return True


def covered_squares(shape: Shape, cols: int, rows: int) -> set[tuple[int, int]]:
    """Quadrados (coluna, linha) do mapa cujo centro está dentro da forma."""
    return {(c, r) for c in range(cols) for r in range(rows) if shape.contains(c + 0.5, r + 0.5)}


def token_squares(x: float, y: float, side: int):
    """Centros dos quadrados que um token de `side`×`side` ocupa (posição pode ser fracionária,
    quando o token foi solto fora da grade)."""
    for i in range(side):
        for j in range(side):
            yield x + i + 0.5, y + j + 0.5


def token_hit(shape: Shape, x: float, y: float, side: int, mode: str = "center") -> bool:
    if mode == "any_part":
        return shape.overlaps_rect(x, y, x + side, y + side)
    return any(shape.contains(cx, cy) for cx, cy in token_squares(x, y, side))
