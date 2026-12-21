from django.contrib import admin

from .models import AppPage


@admin.register(AppPage)
class AppPageAdmin(admin.ModelAdmin):
    list_display = ('title', 'slug', 'updated_at')
    readonly_fields = ('updated_at',)
