import pytest
from django.urls import reverse


@pytest.mark.django_db
def test_health_endpoint(client):
    resp = client.get(reverse("core:health"))
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok" and body["banco"] is True
