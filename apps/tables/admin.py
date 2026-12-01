from django.contrib import admin

from .models import Invite, Table, TableMember


@admin.register(Table)
class TableAdmin(admin.ModelAdmin):
    list_display = ("name", "owner", "created_at")


@admin.register(TableMember)
class TableMemberAdmin(admin.ModelAdmin):
    list_display = ("table", "user", "role", "status")
    list_filter = ("role", "status")


@admin.register(Invite)
class InviteAdmin(admin.ModelAdmin):
    list_display = ("code", "table", "expires_at", "uses", "revoked_at")
