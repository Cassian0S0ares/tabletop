from django.contrib import admin

from .models import Asset, ItemControl, Map, MapItem

admin.site.register([Asset, Map, MapItem, ItemControl])
