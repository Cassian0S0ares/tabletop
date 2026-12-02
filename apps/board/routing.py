from django.urls import re_path

from .consumers import BoardConsumer

websocket_urlpatterns = [
    re_path(r"^ws/mesas/(?P<table_id>[0-9a-f-]{36})/$", BoardConsumer.as_asgi()),
]
