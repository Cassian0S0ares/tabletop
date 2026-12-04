"""Upload e ciclo de vida de imagens (RF-040, RF-050, RNF-S06)."""

import hashlib
import io
import shutil
import uuid
from datetime import timedelta

from django.core.files.base import ContentFile
from django.db import transaction
from django.db.models import ProtectedError, Sum
from django.utils import timezone
from PIL import Image, ImageOps, UnidentifiedImageError

from apps.tables.models import Table, TableMember

from .. import permissions
from ..models import Asset
from .common import lock_table
from .errors import BoardError

MAX_SIDE_PX = 8192
# Teto de pixels totais, para barrar "bombas de descompressão" (8192x8192 = 67 MP cabe).
MAX_PIXELS = 70_000_000
Image.MAX_IMAGE_PIXELS = MAX_PIXELS

DM_MAX_BYTES = 10 * 1024 * 1024
PLAYER_MAX_BYTES = 5 * 1024 * 1024
PLAYER_MAX_ASSETS = 10
TABLE_MAX_BYTES = 200 * 1024 * 1024
UPLOADS_PER_MINUTE = 5

PDF_TYPE = "application/pdf"

FORMATS = {
    "PNG": ("png", "image/png"),
    "JPEG": ("jpg", "image/jpeg"),
    "WEBP": ("webp", "image/webp"),
    "PDF": ("pdf", PDF_TYPE),
}


def _mb(n: int) -> str:
    return f"{n // (1024 * 1024)} MB"


def _reencode(raw: bytes) -> tuple[bytes, str, int, int]:
    """Valida e reprocessa a imagem. Devolve (bytes, formato, largura, altura).

    Reencodar descarta EXIF e qualquer conteúdo embutido. O tipo vem do conteúdo (Pillow), nunca
    da extensão ou do Content-Type enviado pelo cliente.
    """
    try:
        img = Image.open(io.BytesIO(raw))
        fmt = img.format
        if fmt not in FORMATS:
            raise BoardError("invalid_image", "Formato não suportado. Use PNG, JPEG ou WebP.")
        if max(img.size) > MAX_SIDE_PX:
            raise BoardError(
                "invalid_image", f"A imagem passa de {MAX_SIDE_PX} px em um dos lados."
            )
        if getattr(img, "n_frames", 1) > 1:
            img.seek(0)  # animações viram imagem estática
        img.load()
        img = ImageOps.exif_transpose(img)
    except BoardError:
        raise
    except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError):
        raise BoardError("invalid_image", "Arquivo de imagem inválido ou corrompido.") from None

    if fmt == "JPEG" and img.mode not in ("RGB", "L"):
        img = img.convert("RGB")
    out = io.BytesIO()
    if fmt == "JPEG":
        img.save(out, format="JPEG", quality=92, optimize=True)
    elif fmt == "WEBP":
        img.save(out, format="WEBP", quality=92)
    else:
        img.save(out, format="PNG", optimize=True)
    return out.getvalue(), fmt, img.width, img.height


def _check_pdf(raw: bytes) -> None:
    """PDF não é reprocessado: confere só a assinatura do início e o marcador de fim."""
    if b"%%EOF" not in raw[-2048:]:
        raise BoardError("invalid_image", "PDF inválido ou incompleto.")


def _check_rate_limit(member: TableMember) -> None:
    since = timezone.now() - timedelta(minutes=1)
    if Asset.objects.filter(uploaded_by__user_id=member.user_id, created_at__gte=since).count() >= (
        UPLOADS_PER_MINUTE
    ):
        raise BoardError("rate_limited", "Muitos envios seguidos. Aguarde um minuto.")


@transaction.atomic
def upload_asset(member: TableMember, uploaded_file, *, secret: bool = False) -> Asset:
    if not member.is_active:
        raise BoardError("forbidden", "Sem acesso à mesa.")
    if secret and not member.is_dm:
        raise BoardError("forbidden", "Só o mestre envia segredos.")
    limit = DM_MAX_BYTES if member.is_dm else PLAYER_MAX_BYTES
    if uploaded_file.size > limit:
        raise BoardError("invalid_image", f"O arquivo passa do limite de {_mb(limit)}.")
    _check_rate_limit(member)

    raw = uploaded_file.read(limit + 1)
    if raw.startswith(b"%PDF-"):
        # PDF só como segredo do mestre (visualizado à parte, nunca desenhado no mapa)
        if not secret:
            raise BoardError("invalid_image", "PDF só pode ser enviado como segredo do mestre.")
        _check_pdf(raw)
        data, fmt, width, height = raw, "PDF", 0, 0
    else:
        data, fmt, width, height = _reencode(raw)
    sha = hashlib.sha256(data).hexdigest()

    lock_table(member.table_id)  # serializa as checagens de cota
    existing = Asset.objects.filter(table_id=member.table_id, sha256=sha).first()
    if existing is not None:  # mesma imagem já enviada nesta mesa: reaproveita
        if secret and not existing.is_secret:
            existing.is_secret = True
            existing.save(update_fields=["is_secret"])
        return existing

    if not member.is_dm:
        mine = Asset.objects.filter(uploaded_by=member).count()
        if mine >= PLAYER_MAX_ASSETS:
            raise BoardError(
                "limit_reached", f"Você já tem {PLAYER_MAX_ASSETS} imagens. Exclua alguma antes."
            )
    used = Asset.objects.filter(table_id=member.table_id).aggregate(t=Sum("size_bytes"))["t"] or 0
    if used + len(data) > TABLE_MAX_BYTES:
        raise BoardError("limit_reached", f"A mesa atingiu o limite de {_mb(TABLE_MAX_BYTES)}.")

    ext, mime = FORMATS[fmt]
    asset = Asset(
        table_id=member.table_id,
        uploaded_by=member,
        content_type=mime,
        width_px=width,
        height_px=height,
        size_bytes=len(data),
        sha256=sha,
        is_secret=secret,
    )
    asset.file.save(f"{uuid.uuid4().hex}.{ext}", ContentFile(data), save=False)
    asset.save()
    return asset


@transaction.atomic
def delete_asset(member: TableMember, asset_id) -> None:
    try:
        asset = Asset.objects.select_for_update().get(pk=asset_id, table_id=member.table_id)
    except Asset.DoesNotExist:
        raise BoardError("not_found", "Imagem não encontrada.") from None
    if not permissions.can_delete_asset(member, asset):
        raise BoardError("forbidden", "Você só pode excluir as imagens que enviou.")
    try:
        file = asset.file
        asset.delete()
    except ProtectedError:
        raise BoardError(
            "in_use", "A imagem está em uso por um item. Troque ou exclua o item antes."
        ) from None
    transaction.on_commit(lambda: file.delete(save=False))


def purge_table_files(table: Table) -> None:
    """Remove do armazenamento os arquivos da mesa (chamado ao encerrá-la; RF-013)."""
    for asset in Asset.objects.filter(table=table):
        asset.file.delete(save=False)
    # Sobras do diretório da mesa (se for armazenamento local)
    try:
        from django.conf import settings

        shutil.rmtree(settings.MEDIA_ROOT / "tables" / str(table.pk), ignore_errors=True)
    except Exception:  # armazenamento remoto: nada a fazer aqui
        pass
