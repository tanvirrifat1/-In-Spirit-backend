from django.contrib import admin
from django.contrib.auth.admin import UserAdmin as BaseUserAdmin
from .models import User, OTP, Friendlist, FriendRequest, BlockedUser, UserReport, Feedback


@admin.register(User)
class UserAdmin(BaseUserAdmin):
    list_display = ('email', 'username', 'name', 'subscription_status', 'is_active', 'is_staff', 'is_verified')
    list_filter = ('subscription_status', 'is_active', 'is_staff', 'is_superuser', 'is_verified')
    search_fields = ('email', 'username', 'name')
    ordering = ('email',)

    fieldsets = (
        (None, {'fields': ('email', 'password')}),
        ('Personal Info', {'fields': ('name', 'username', 'profile_photo', 'about')}),
        ('Subscription & Social', {'fields': ('subscription_status', 'stripe_customer_id', 'facebook_id', 'instagram_id', 'twitter_id', 'thread_id', 'pass_reset')}),
        ('Permissions', {'fields': ('is_active', 'is_staff', 'is_superuser', 'is_verified', 'groups', 'user_permissions')}),
        ('Important dates', {'fields': ('last_login', 'date_joined')}),
    )
    add_fieldsets = (
        (None, {
            'classes': ('wide',),
            'fields': ('email', 'username', 'name', 'password', 'is_staff', 'is_active', 'is_verified'),
        }),
    )


@admin.register(Friendlist)
class FriendlistAdmin(admin.ModelAdmin):
    list_display = ('user', 'friends', 'is_following', 'created_at')
    list_filter = ('is_following',)
    search_fields = ('user__email', 'user__username', 'friends__email', 'friends__username')


@admin.register(UserReport)
class UserReportAdmin(admin.ModelAdmin):
    list_display = ('reported_user', 'reason', 'reporter', 'is_reviewed', 'created_at')
    list_filter = ('reason', 'is_reviewed')
    search_fields = ('reported_user__username', 'reporter__username', 'details')
    list_editable = ('is_reviewed',)


@admin.register(Feedback)
class FeedbackAdmin(admin.ModelAdmin):
    list_display = ('user', 'message', 'is_reviewed', 'created_at')
    list_filter = ('is_reviewed',)
    search_fields = ('user__email', 'user__username', 'message')
    list_editable = ('is_reviewed',)
    readonly_fields = ('user', 'message', 'created_at')
