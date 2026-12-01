from django.urls import path

from . import views

app_name = "tables"
urlpatterns = [
    path("", views.table_list, name="list"),
    path("mesas/nova/", views.table_create, name="create"),
    path("mesas/<uuid:table_id>/", views.table_detail, name="detail"),
    path("mesas/<uuid:table_id>/renomear/", views.table_rename, name="rename"),
    path("mesas/<uuid:table_id>/encerrar/", views.table_delete, name="delete"),
    path("mesas/<uuid:table_id>/sair/", views.table_leave, name="leave"),
    path("mesas/<uuid:table_id>/convite/novo/", views.invite_create, name="invite-create"),
    path("mesas/<uuid:table_id>/convite/revogar/", views.invite_revoke, name="invite-revoke"),
    path(
        "mesas/<uuid:table_id>/participantes/<uuid:member_id>/remover/",
        views.member_remove,
        name="member-remove",
    ),
    path(
        "mesas/<uuid:table_id>/participantes/<uuid:member_id>/banir/",
        views.member_ban,
        name="member-ban",
    ),
    path(
        "mesas/<uuid:table_id>/participantes/<uuid:member_id>/desbanir/",
        views.member_unban,
        name="member-unban",
    ),
    path("entrar/", views.join_by_code_form, name="join-code"),
    path("entrar/<str:code>/", views.join_confirm, name="join"),
]
