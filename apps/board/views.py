from django.contrib.auth.decorators import login_required
from django.http import FileResponse, Http404
from django.shortcuts import render

from apps.tables.services import get_active_member, touch_access

from . import permissions
from .models import Asset
from .services.snapshot import build_snapshot


@login_required
def board_page(request, table_id):
    member = get_active_member(request.user, table_id)
    if member is None:
        raise Http404
    touch_access(member)
    return render(
        request,
        "board/board.html",
        {"table": member.table, "member": member, "snapshot": build_snapshot(member)},
    )


@login_required
def media(request, asset_id):
    """Entrega a imagem só a quem participa da mesa dela (RNF-S07)."""
    try:
        asset = Asset.objects.select_related("table").get(pk=asset_id)
    except Asset.DoesNotExist:
        raise Http404 from None
    member = get_active_member(request.user, asset.table_id)
    if member is None or not permissions.can_view_asset(member, asset):
        raise Http404
    response = FileResponse(asset.file.open("rb"), content_type=asset.content_type)
    # O nome do arquivo é imutável (UUID), então o cache pode ser longo e só do navegador.
    response["Cache-Control"] = "private, max-age=31536000, immutable"
    response["X-Content-Type-Options"] = "nosniff"
    if asset.content_type == "application/pdf":
        response["Content-Disposition"] = f'inline; filename="{asset.pk}.pdf"'
        # O visualizador de segredos abre o PDF num iframe da própria página: libera só a
        # mesma origem (o padrão do site é DENY / frame-ancestors 'none')
        response["X-Frame-Options"] = "SAMEORIGIN"
        response["Content-Security-Policy"] = "frame-ancestors 'self'"
    return response
