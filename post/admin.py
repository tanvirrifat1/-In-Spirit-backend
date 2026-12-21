from django.contrib import admin

from .models import Report


@admin.register(Report)
class ReportAdmin(admin.ModelAdmin):
    """Reported posts: review them and set the status."""

    list_display = ('id', 'post', 'post_author', 'user', 'complaint_type', 'status', 'created_at')
    list_filter = ('status', 'complaint_type', 'created_at')
    list_editable = ('status',)
    search_fields = ('post__content', 'user__email', 'user__username', 'details')
    readonly_fields = ('post', 'user', 'complaint_type', 'details', 'post_content', 'created_at')
    fields = ('post', 'post_content', 'user', 'complaint_type', 'details', 'status', 'created_at')
    list_select_related = ('post__user', 'user')
    actions = ('mark_reviewed', 'mark_dismissed')

    @admin.display(description='Post author')
    def post_author(self, obj):
        return obj.post.user

    @admin.display(description='Post content')
    def post_content(self, obj):
        return obj.post.content

    @admin.action(description='Mark selected reports as reviewed')
    def mark_reviewed(self, request, queryset):
        queryset.update(status=Report.Status.REVIEWED)

    @admin.action(description='Mark selected reports as dismissed')
    def mark_dismissed(self, request, queryset):
        queryset.update(status=Report.Status.DISMISSED)

    def has_add_permission(self, request):
        return False  # reports come from the app
