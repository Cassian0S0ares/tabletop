from django.contrib import admin
from django.urls import include, path

urlpatterns = [
    path("admin/", admin.site.urls),
    path("saude/", include("apps.core.urls")),
    path("contas/", include("apps.accounts.urls")),
    path("", include("apps.board.urls")),
    path("", include("apps.tables.urls")),
]
