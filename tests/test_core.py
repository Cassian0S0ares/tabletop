import pytest
from django.urls import reverse


@pytest.mark.django_db
def test_health_endpoint(client):
    resp = client.get(reverse("core:health"))
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok" and body["banco"] is True


@pytest.mark.django_db
def test_security_headers_on_pages(client):
    resp = client.get(reverse("accounts:login"))
    csp = resp.headers["Content-Security-Policy"]
    assert "script-src 'self'" in csp and "frame-ancestors 'none'" in csp
    assert "unsafe-eval" not in csp
    assert resp.headers["X-Content-Type-Options"] == "nosniff"
    assert resp.headers["X-Frame-Options"] == "DENY"
    assert resp.headers["Referrer-Policy"] == "same-origin"
    assert "camera=()" in resp.headers["Permissions-Policy"]


@pytest.mark.django_db
def test_load_prep_refuses_without_debug(settings):
    from django.core.management import CommandError, call_command

    settings.DEBUG = False
    with pytest.raises(CommandError):
        call_command("preparar_carga")


@pytest.mark.django_db
def test_load_prep_creates_tables_with_sessions(settings, capsys):
    import json

    from django.core.management import call_command

    settings.DEBUG = True
    call_command("preparar_carga", "--mesas", "1", "--jogadores", "2")
    plan = json.loads(capsys.readouterr().out)
    clients = plan["tables"][0]["clients"]
    assert len(clients) == 3 and clients[0]["token"] is None and clients[1]["token"]


@pytest.mark.django_db
def test_load_prep_can_run_twice(settings, capsys):
    from django.core.management import call_command

    settings.DEBUG = True
    call_command("preparar_carga", "--mesas", "1", "--jogadores", "1")
    call_command("preparar_carga", "--mesas", "1", "--jogadores", "1")
    capsys.readouterr()
