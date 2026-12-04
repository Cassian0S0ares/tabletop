import io

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse
from PIL import Image

from apps.board.models import Asset
from apps.board.services import assets, items
from apps.board.services.errors import BoardError
from apps.tables import services as table_services
from tests.conftest import png_bytes

pytestmark = pytest.mark.django_db


def code_of(exc_info) -> str:
    return exc_info.value.code


def distinct(i: int) -> SimpleUploadedFile:
    """Imagem diferente a cada i (para não cair na deduplicação)."""
    return SimpleUploadedFile("a.png", png_bytes(color=(i % 256, (i * 7) % 256, 90)), "image/png")


@pytest.fixture(autouse=True)
def relaxed_rate_limit(monkeypatch):
    monkeypatch.setattr(assets, "UPLOADS_PER_MINUTE", 1000)


def test_upload_creates_reprocessed_asset(dm_member, make_upload):
    asset = assets.upload_asset(dm_member, make_upload(png_bytes(32, 20)))
    assert (asset.width_px, asset.height_px, asset.content_type) == (32, 20, "image/png")
    assert asset.file.name.startswith(f"tables/{dm_member.table_id}/")
    assert asset.file.name.endswith(".png")


def test_same_image_twice_reuses_asset(dm_member, make_upload):
    first = assets.upload_asset(dm_member, make_upload())
    second = assets.upload_asset(dm_member, make_upload())
    assert first.pk == second.pk and Asset.objects.count() == 1


def test_jpeg_exif_is_stripped(dm_member):
    img = Image.new("RGB", (10, 10), (10, 200, 10))
    exif = Image.Exif()
    exif[0x010F] = "Câmera Secreta"  # fabricante
    buf = io.BytesIO()
    img.save(buf, format="JPEG", exif=exif)
    assert b"C\xc3\xa2mera Secreta" in buf.getvalue() or b"mera Secreta" in buf.getvalue()

    asset = assets.upload_asset(
        dm_member, SimpleUploadedFile("foto.jpg", buf.getvalue(), "image/jpeg")
    )
    stored = asset.file.read()
    assert b"mera Secreta" not in stored
    assert len(Image.open(io.BytesIO(stored)).getexif()) == 0


@pytest.mark.parametrize(
    "data",
    [
        b"isto nao e uma imagem",
        b"GIF89a\x01\x00\x01\x00\x00\x00\x00;",  # GIF não é aceito
        b"<svg xmlns='http://www.w3.org/2000/svg'><script>alert(1)</script></svg>",
        png_bytes()[:40],  # PNG truncado
    ],
)
def test_invalid_content_is_rejected_regardless_of_name_and_type(dm_member, data):
    upload = SimpleUploadedFile("mapa.png", data, "image/png")  # mentindo extensão e tipo
    with pytest.raises(BoardError) as exc:
        assets.upload_asset(dm_member, upload)
    assert code_of(exc) == "invalid_image"
    assert Asset.objects.count() == 0


def test_dimension_limit(dm_member):
    wide = png_bytes(assets.MAX_SIDE_PX + 1, 1)
    with pytest.raises(BoardError) as exc:
        assets.upload_asset(dm_member, SimpleUploadedFile("w.png", wide, "image/png"))
    assert code_of(exc) == "invalid_image"


def test_size_limits_by_role(dm_member, player_member):
    too_big_for_player = SimpleUploadedFile("g.png", b"x" * (assets.PLAYER_MAX_BYTES + 1))
    with pytest.raises(BoardError) as exc:
        assets.upload_asset(player_member, too_big_for_player)
    assert code_of(exc) == "invalid_image" and "5 MB" in exc.value.message
    # Para o mestre o limite é maior: o arquivo passa do tamanho, mas falha só por ser inválido.
    dm_big = SimpleUploadedFile("g.png", b"x" * (assets.PLAYER_MAX_BYTES + 1))
    with pytest.raises(BoardError) as exc:
        assets.upload_asset(dm_member, dm_big)
    assert "5 MB" not in exc.value.message


def test_player_image_quota(player_member):
    for i in range(assets.PLAYER_MAX_ASSETS):
        assets.upload_asset(player_member, distinct(i))
    with pytest.raises(BoardError) as exc:
        assets.upload_asset(player_member, distinct(99))
    assert code_of(exc) == "limit_reached"


def test_dm_has_no_per_user_quota(dm_member):
    for i in range(assets.PLAYER_MAX_ASSETS + 2):
        assets.upload_asset(dm_member, distinct(i))
    assert Asset.objects.count() == assets.PLAYER_MAX_ASSETS + 2


def test_table_quota(dm_member, monkeypatch):
    monkeypatch.setattr(assets, "TABLE_MAX_BYTES", 10)
    with pytest.raises(BoardError) as exc:
        assets.upload_asset(dm_member, distinct(1))
    assert code_of(exc) == "limit_reached"


def test_rate_limit(dm_member, monkeypatch):
    monkeypatch.setattr(assets, "UPLOADS_PER_MINUTE", 2)
    assets.upload_asset(dm_member, distinct(1))
    assets.upload_asset(dm_member, distinct(2))
    with pytest.raises(BoardError) as exc:
        assets.upload_asset(dm_member, distinct(3))
    assert code_of(exc) == "rate_limited"


# --- Exclusão -----------------------------------------------------------------------------------


def test_player_deletes_only_own_assets(
    dm_member, player_member, django_capture_on_commit_callbacks
):
    mine = assets.upload_asset(player_member, distinct(1))
    dms = assets.upload_asset(dm_member, distinct(2))
    with pytest.raises(BoardError) as exc:
        assets.delete_asset(player_member, dms.pk)
    assert code_of(exc) == "forbidden"
    path = mine.file.path
    with django_capture_on_commit_callbacks(execute=True):
        assets.delete_asset(player_member, mine.pk)
    assert not Asset.objects.filter(pk=mine.pk).exists()
    import os

    assert not os.path.exists(path)
    assets.delete_asset(dm_member, dms.pk)  # mestre exclui qualquer uma


def test_asset_in_use_cannot_be_deleted(dm_member, asset, mk_item):
    item = mk_item()
    items.update_item(dm_member, item.pk, 1, {"asset_id": str(asset.pk)})
    with pytest.raises(BoardError) as exc:
        assets.delete_asset(dm_member, asset.pk)
    assert code_of(exc) == "in_use"
    assert Asset.objects.filter(pk=asset.pk).exists()


def test_cannot_delete_asset_of_another_table(dm_member, outsider, make_upload):
    other = table_services.create_table(outsider, "Outra")
    foreign = assets.upload_asset(table_services.get_active_member(outsider, other.pk), distinct(5))
    with pytest.raises(BoardError) as exc:
        assets.delete_asset(dm_member, foreign.pk)
    assert code_of(exc) == "not_found"


def test_deleting_table_removes_files(dm_member, asset):
    path = asset.file.path
    import os

    assert os.path.exists(path)
    table_services.delete_table(dm_member, dm_member.table.name)
    assert not os.path.exists(path)


# --- Entrega de mídia (RNF-S07) -----------------------------------------------------------------


def test_media_is_served_to_members_only(
    client, login, asset, player_member, player_user, outsider
):
    url = reverse("board:media", args=[asset.pk])
    login(player_user)
    resp = client.get(url)
    assert resp.status_code == 200
    assert resp["Content-Type"] == "image/png"
    assert resp["X-Content-Type-Options"] == "nosniff"
    assert "private" in resp["Cache-Control"]
    b"".join(resp.streaming_content)

    login(outsider)
    assert client.get(url).status_code == 404


def test_media_requires_login(client, asset):
    resp = client.get(reverse("board:media", args=[asset.pk]))
    assert resp.status_code == 302 and "/contas/entrar/" in resp.url


def test_removed_member_loses_media_access(
    client, login, dm_member, asset, player_member, player_user
):
    table_services.remove_member(dm_member, player_member.pk)
    login(player_user)
    assert client.get(reverse("board:media", args=[asset.pk])).status_code == 404


# --- Segredos do mestre ------------------------------------------------------------------------


def test_secret_image_hidden_from_players_until_revealed(
    client, login, dm_member, player_member, player_user, make_upload, mk_item
):
    from apps.board.services.snapshot import build_snapshot

    secret = assets.upload_asset(dm_member, make_upload(), secret=True)
    url = reverse("board:media", args=[secret.pk])
    item = mk_item(kind="secret", name="Carta", asset_id=str(secret.pk), visible_to_players=False)
    login(player_user)

    assert client.get(url).status_code == 404
    snap = build_snapshot(player_member)
    assert str(secret.pk) not in {a["id"] for a in snap["assets"]}
    assert snap["items"] == []
    with pytest.raises(BoardError) as exc:  # nem adivinhando o id dá para pôr no próprio token
        items._get_asset(player_member, secret.pk)
    assert code_of(exc) == "not_found"

    items.update_item(dm_member, item.pk, item.version, {"visible_to_players": True})
    assert client.get(url).status_code == 200
    snap = build_snapshot(player_member)
    assert snap["items"][0]["kind"] == "secret"
    assert snap["items"][0]["asset_url"] == url
    assert build_snapshot(dm_member)["assets"][0]["secret"] is True


def test_only_dm_uploads_secrets_and_secret_needs_image(player_member, dm_member, make_upload):
    with pytest.raises(BoardError) as exc:
        assets.upload_asset(player_member, make_upload(), secret=True)
    assert code_of(exc) == "forbidden"
    with pytest.raises(BoardError) as exc:
        items.create_item(dm_member, {"kind": "secret", "name": "Carta", "x": 1, "y": 1})
    assert code_of(exc) == "invalid_value"


PDF = b"%PDF-1.4\n1 0 obj\n<< /Type /Catalog >>\nendobj\ntrailer\n<< /Root 1 0 R >>\n%%EOF\n"


def test_pdf_only_as_dm_secret_and_only_in_secret_items(
    client, login, dm_member, player_member, player_user, make_upload, mk_item
):
    pdf = lambda: make_upload(PDF, "carta.pdf", "application/pdf")  # noqa: E731
    with pytest.raises(BoardError):
        assets.upload_asset(dm_member, pdf())  # não secreto
    with pytest.raises(BoardError):
        assets.upload_asset(player_member, pdf(), secret=True)
    with pytest.raises(BoardError) as exc:
        assets.upload_asset(dm_member, make_upload(PDF[:-7], "a.pdf"), secret=True)
    assert code_of(exc) == "invalid_image"

    doc = assets.upload_asset(dm_member, pdf(), secret=True)
    assert (doc.content_type, doc.is_secret) == ("application/pdf", True)
    with pytest.raises(BoardError) as exc:
        mk_item(kind="object", name="Baú", asset_id=str(doc.pk))
    assert code_of(exc) == "invalid_value"

    item = mk_item(kind="secret", name="Carta", asset_id=str(doc.pk), visible_to_players=True)
    with pytest.raises(BoardError):  # nem vira fundo do mapa
        items.update_item(dm_member, item.pk, item.version, {"kind": "map_image"})
    login(player_user)
    resp = client.get(reverse("board:media", args=[doc.pk]))
    assert resp.status_code == 200
    assert resp["Content-Type"] == "application/pdf"
    assert resp["Content-Disposition"].startswith("inline")
    assert resp["X-Frame-Options"] == "SAMEORIGIN"  # abre no iframe do visualizador
    assert resp["Content-Security-Policy"] == "frame-ancestors 'self'"
    assert b"".join(resp.streaming_content) == PDF
