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
