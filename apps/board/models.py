import uuid

from django.db import models
from django.db.models import Q

from apps.tables.models import Table, TableMember


def asset_path(instance, filename: str) -> str:
    return f"tables/{instance.table_id}/{filename}"


class Asset(models.Model):
    """Imagem enviada por um participante e já reprocessada pelo servidor."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    table = models.ForeignKey(Table, on_delete=models.CASCADE, related_name="assets")
    uploaded_by = models.ForeignKey(TableMember, on_delete=models.CASCADE, related_name="uploads")
    file = models.FileField(upload_to=asset_path, max_length=200)
    content_type = models.CharField(max_length=20)
    width_px = models.PositiveIntegerField()
    height_px = models.PositiveIntegerField()
    size_bytes = models.PositiveIntegerField()
    sha256 = models.CharField(max_length=64)
    # Segredo do mestre: jogadores só recebem a imagem quando um item visível a usa.
    is_secret = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["table", "sha256"], name="unique_asset_per_table"),
        ]
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.id} ({self.content_type})"


class Map(models.Model):
    """Mapa em grade quadrada (1 quadrado = 1,5 m). Só um por mesa fica ativo."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    table = models.ForeignKey(Table, on_delete=models.CASCADE, related_name="maps")
    name = models.CharField(max_length=60)
    cols = models.PositiveSmallIntegerField()
    rows = models.PositiveSmallIntegerField()
    is_active = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["table"], condition=Q(is_active=True), name="unique_active_map_per_table"
            ),
            models.CheckConstraint(
                condition=Q(cols__gte=1, cols__lte=100, rows__gte=1, rows__lte=100),
                name="map_size_1_100",
            ),
        ]

    def __str__(self):
        return self.name


class MapItem(models.Model):
    class Kind(models.TextChoices):
        MAP_IMAGE = "map_image", "Imagem de mapa"
        TOKEN = "token", "Token"
        OBJECT = "object", "Objeto"
        SECRET = "secret", "Segredo do mestre"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    map = models.ForeignKey(Map, on_delete=models.CASCADE, related_name="items")
    kind = models.CharField(max_length=10, choices=Kind.choices)
    name = models.CharField(max_length=60)
    # Posição do canto superior esquerdo e tamanho, em quadrados.
    x = models.DecimalField(max_digits=7, decimal_places=2)
    y = models.DecimalField(max_digits=7, decimal_places=2)
    w = models.DecimalField(max_digits=7, decimal_places=2)
    h = models.DecimalField(max_digits=7, decimal_places=2)
    rotation = models.PositiveSmallIntegerField(default=0)
    z = models.IntegerField(default=0)
    asset = models.ForeignKey(
        Asset, null=True, blank=True, on_delete=models.PROTECT, related_name="items"
    )
    color = models.CharField(max_length=7, blank=True, default="")
    visible_to_players = models.BooleanField(default=True)
    locked = models.BooleanField(default=False)
    # Condições e efeitos de status (chaves de conditions.py; exaustão como "exhaustion:N")
    conditions = models.JSONField(default=list, blank=True)
    # Controle otimista de concorrência: +1 a cada alteração.
    version = models.PositiveIntegerField(default=1)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        indexes = [models.Index(fields=["map"])]
        constraints = [
            models.CheckConstraint(condition=Q(w__gt=0, h__gt=0), name="item_size_positive"),
            models.CheckConstraint(
                condition=Q(rotation__gte=0, rotation__lt=360), name="item_rotation_valid"
            ),
        ]

    def __str__(self):
        return f"{self.name} ({self.kind})"


class ItemControl(models.Model):
    """Quais jogadores podem mover um item."""

    item = models.ForeignKey(MapItem, on_delete=models.CASCADE, related_name="controls")
    member = models.ForeignKey(TableMember, on_delete=models.CASCADE, related_name="controls")

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["item", "member"], name="unique_item_control"),
        ]

    def __str__(self):
        return f"{self.member_id} controla {self.item_id}"


class Connection(models.Model):
    """Conexão WebSocket aberta (uma por aba). Base da presença (RF-058).

    Fica no banco para valer com vários processos. Uma aba que caiu sem avisar (processo morto)
    deixa de contar quando `last_seen` envelhece: o cliente manda `ping` a cada 25 s.
    """

    channel_name = models.CharField(max_length=200, primary_key=True)
    table = models.ForeignKey(Table, on_delete=models.CASCADE, related_name="connections")
    member = models.ForeignKey(TableMember, on_delete=models.CASCADE, related_name="connections")
    last_seen = models.DateTimeField()

    class Meta:
        indexes = [models.Index(fields=["table", "last_seen"])]

    def __str__(self):
        return f"{self.member_id} em {self.table_id}"


class AreaEffect(models.Model):
    """Área de efeito sobre o mapa (§3.7). Tamanhos sempre em quadrados inteiros."""

    class Shape(models.TextChoices):
        SPHERE = "sphere", "Esfera"
        CYLINDER = "cylinder", "Cilindro"
        CUBE = "cube", "Cubo"
        CONE = "cone", "Cone"
        LINE = "line", "Linha"

    class Status(models.TextChoices):
        PREVIEW = "preview", "Posicionando"
        ACTIVE = "active", "Confirmada"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    map = models.ForeignKey(Map, on_delete=models.CASCADE, related_name="areas")
    created_by = models.ForeignKey(TableMember, on_delete=models.CASCADE, related_name="areas")
    caster_token = models.ForeignKey(
        MapItem, null=True, blank=True, on_delete=models.SET_NULL, related_name="cast_areas"
    )
    shape = models.CharField(max_length=10, choices=Shape.choices)
    # Origem em quadrados, múltiplos de 0,5 (vértice ou centro de quadrado)
    origin_x = models.DecimalField(max_digits=6, decimal_places=1)
    origin_y = models.DecimalField(max_digits=6, decimal_places=1)
    direction_deg = models.PositiveSmallIntegerField(default=0)
    size = models.PositiveSmallIntegerField()  # raio, lado ou comprimento
    width = models.PositiveSmallIntegerField(null=True, blank=True)  # só linha
    height = models.PositiveSmallIntegerField(null=True, blank=True)  # só cilindro (informativo)

    class CoverMode(models.TextChoices):
        CENTER = "center", "Centro do quadrado"
        ANY_PART = "any_part", "Qualquer parte"

    cover_mode = models.CharField(max_length=10, choices=CoverMode.choices, default="center")
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.PREVIEW)
    affected_token_ids = models.JSONField(default=list, blank=True)
    # Ajuste manual do mestre (RF-064): {"add": [ids], "remove": [ids]}
    manual_overrides = models.JSONField(default=dict, blank=True)
    label = models.CharField(max_length=40, blank=True, default="")
    color = models.CharField(max_length=7)
    expires_at = models.DateTimeField(null=True, blank=True)  # nulo e ativa = "até remover"
    version = models.PositiveIntegerField(default=1)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["created_at"]
        indexes = [models.Index(fields=["map", "expires_at"])]
        constraints = [
            models.CheckConstraint(condition=Q(size__gte=1, size__lte=60), name="area_size_1_60"),
            models.CheckConstraint(
                condition=Q(direction_deg__gte=0, direction_deg__lt=360),
                name="area_direction_valid",
            ),
            models.CheckConstraint(
                condition=(Q(shape="line") & Q(width__isnull=False))
                | (~Q(shape="line") & Q(width__isnull=True)),
                name="area_width_only_line",
            ),
            models.CheckConstraint(
                condition=Q(shape="cylinder") | Q(height__isnull=True),
                name="area_height_only_cylinder",
            ),
        ]

    def __str__(self):
        return f"{self.get_shape_display()} {self.size} ({self.status})"
