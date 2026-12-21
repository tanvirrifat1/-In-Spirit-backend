from django.contrib import admin
from .models import FamilyMember, FamilyRelation, Person, Memory, MemoryImage

@admin.register(Person)
class PersonAdmin(admin.ModelAdmin):
    list_display = ['full_name', 'date_of_birth', 'date_of_death', 'privacy']
    list_filter = ['privacy', 'date_of_birth', 'date_of_death']
    search_fields = ['full_name', 'description']
    ordering = ['full_name']

@admin.register(Memory)
class MemoryAdmin(admin.ModelAdmin):
    list_display = ['title', 'person', 'user', 'date_of_memory', 'created_at']
    list_filter = ['date_of_memory', 'created_at', 'person']
    search_fields = ['title', 'description', 'person__full_name', 'user__username']
    ordering = ['-created_at']

@admin.register(MemoryImage)
class MemoryImageAdmin(admin.ModelAdmin):
    list_display = ['id', 'memory', 'image']
    list_filter = ['memory__person', 'memory__user']
    search_fields = ['memory__title', 'memory__person__full_name']

@admin.register(FamilyMember)
class FamilyMemberAdmin(admin.ModelAdmin):
    list_display = ['id', 'name', 'owner', 'is_me', 'gender', 'birth_date', 'death_date', 'memorial']
    list_filter = ['is_me', 'gender']
    search_fields = ['name', 'owner__username', 'owner__email']

@admin.register(FamilyRelation)
class FamilyRelationAdmin(admin.ModelAdmin):
    list_display = ['id', 'owner', 'from_member', 'kind', 'to_member']
    list_filter = ['kind']
