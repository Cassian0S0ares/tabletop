import pytest
from django.contrib.auth import get_user_model

from apps.tables import services

User = get_user_model()
PASSWORD = "uma-senha-bem-longa-123"


def make_user(email, name=None, verified=True):
    return User.objects.create_user(
        email=email,
        password=PASSWORD,
        display_name=name or email.split("@")[0],
        email_verified=verified,
    )


@pytest.fixture
def dm_user(db):
    return make_user("mestre@example.com", "Mestre")


@pytest.fixture
def player_user(db):
    return make_user("jogador@example.com", "Jogador")


@pytest.fixture
def outsider(db):
    return make_user("fora@example.com", "Fora")


@pytest.fixture
def table(dm_user):
    return services.create_table(dm_user, "Mina Perdida")


@pytest.fixture
def dm_member(table, dm_user):
    return services.get_active_member(dm_user, table.pk)


@pytest.fixture
def invite(dm_member):
    return services.create_invite(dm_member)


@pytest.fixture
def player_member(invite, player_user):
    member, _ = services.join_with_code(player_user, invite.code)
    return member


@pytest.fixture
def login(client):
    def _login(user):
        client.force_login(user, backend="apps.accounts.backends.EmailBackend")
        return client

    return _login


# --- Tabuleiro --------------------------------------------------------------------------------


def png_bytes(width=16, height=16, color=(200, 30, 30)):
    import io

    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGB", (width, height), color).save(buf, format="PNG")
    return buf.getvalue()


@pytest.fixture
def png():
    return png_bytes


@pytest.fixture
def make_upload():
    from django.core.files.uploadedfile import SimpleUploadedFile

    def _make(data=None, name="img.png", content_type="image/png"):
        return SimpleUploadedFile(name, data if data is not None else png_bytes(), content_type)

    return _make


@pytest.fixture
def asset(dm_member, make_upload):
    from apps.board.services import assets

    return assets.upload_asset(dm_member, make_upload())


@pytest.fixture
def mk_item(dm_member):
    """Cria um item no mapa ativo como mestre. Token de 1x1 em (2,2) por padrão."""
    from apps.board.services import items

    def _mk(**kw):
        data = {"kind": "token", "name": "Goblin", "x": 2, "y": 2, "w": 1, "h": 1}
        data.update(kw)
        item, _ = items.create_item(dm_member, data)
        return item

    return _mk
