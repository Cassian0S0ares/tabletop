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
