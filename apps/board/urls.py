from django.urls import path

from . import api, views

app_name = "board"

T = "mesas/<uuid:table_id>"
urlpatterns = [
    path("midia/<uuid:asset_id>/", views.media, name="media"),
    path(f"{T}/mapa/", views.board_page, name="page"),
    path(f"{T}/api/estado/", api.state, name="api-state"),
    path(f"{T}/api/imagens/", api.asset_upload, name="api-asset-upload"),
    path(f"{T}/api/imagens/<uuid:asset_id>/", api.asset_delete, name="api-asset-delete"),
    path(f"{T}/api/mapas/", api.map_create, name="api-map-create"),
    path(f"{T}/api/mapas/<uuid:map_id>/", api.map_detail, name="api-map-detail"),
    path(f"{T}/api/mapas/<uuid:map_id>/ativar/", api.map_activate, name="api-map-activate"),
    path(f"{T}/api/itens/", api.item_create, name="api-item-create"),
    path(f"{T}/api/itens/<uuid:item_id>/", api.item_detail, name="api-item-detail"),
    path(f"{T}/api/itens/<uuid:item_id>/ajustar/", api.item_adjust, name="api-item-adjust"),
    path(f"{T}/api/itens/<uuid:item_id>/mover/", api.item_move, name="api-item-move"),
    path(f"{T}/api/itens/<uuid:item_id>/imagem/", api.item_set_image, name="api-item-image"),
    path(
        f"{T}/api/itens/<uuid:item_id>/condicoes/",
        api.item_set_conditions,
        name="api-item-conditions",
    ),
    path(f"{T}/api/itens/<uuid:item_id>/duplicar/", api.item_duplicate, name="api-item-duplicate"),
]
