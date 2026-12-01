import uuid

from django.conf import settings
from django.db import models
from django.utils import timezone


class Table(models.Model):
    """Mesa de jogo. O dono é o mestre."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    name = models.CharField("nome", max_length=60)
    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="owned_tables"
    )
    # Contador monotônico de eventos da mesa (usado a partir da Fase 3).
    seq = models.BigIntegerField(default=0)
    max_players = models.PositiveSmallIntegerField(default=6)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=models.Q(max_players__gte=1, max_players__lte=6),
                name="table_max_players_1_6",
            )
        ]

    def __str__(self):
        return self.name


class TableMember(models.Model):
    class Role(models.TextChoices):
        DM = "dm", "Mestre"
        PLAYER = "player", "Jogador"

    class Status(models.TextChoices):
        ACTIVE = "active", "Ativo"
        REMOVED = "removed", "Removido"
        BANNED = "banned", "Banido"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    table = models.ForeignKey(Table, on_delete=models.CASCADE, related_name="members")
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="memberships"
    )
    role = models.CharField(max_length=10, choices=Role.choices, default=Role.PLAYER)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.ACTIVE)
    joined_at = models.DateTimeField(default=timezone.now)
    last_accessed_at = models.DateTimeField(default=timezone.now)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["table", "user"], name="unique_member_per_table"),
            models.UniqueConstraint(
                fields=["table"],
                condition=models.Q(role="dm"),
                name="unique_dm_per_table",
            ),
        ]
        indexes = [models.Index(fields=["user", "status"])]

    def __str__(self):
        return f"{self.user} @ {self.table} ({self.role})"

    @property
    def is_dm(self) -> bool:
        return self.role == self.Role.DM

    @property
    def is_active(self) -> bool:
        return self.status == self.Status.ACTIVE


class Invite(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    table = models.ForeignKey(Table, on_delete=models.CASCADE, related_name="invites")
    code = models.CharField(max_length=8, unique=True)
    created_by = models.ForeignKey(TableMember, on_delete=models.CASCADE, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField(null=True, blank=True)
    max_uses = models.PositiveIntegerField(null=True, blank=True)
    uses = models.PositiveIntegerField(default=0)
    revoked_at = models.DateTimeField(null=True, blank=True)

    def __str__(self):
        return self.code

    def is_usable(self, now=None) -> bool:
        now = now or timezone.now()
        if self.revoked_at is not None:
            return False
        if self.expires_at is not None and now >= self.expires_at:
            return False
        return not (self.max_uses is not None and self.uses >= self.max_uses)
