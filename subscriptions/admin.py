from django.contrib import admin
from .models import Plan, Subscription, WebhookEvent

@admin.register(Plan)
class PlanAdmin(admin.ModelAdmin):
    """The plans shown in the app. Changing the price or interval creates a
    new Stripe price on the next purchase; current subscribers keep theirs.
    Untick "is active" to stop selling a plan."""
    list_display = [
        'name', 'price', 'interval', 'interval_count', 'trial_period_days',
        'photo_limit', 'video_limit', 'is_active',
    ]
    list_editable = ['is_active']
    list_filter = ['interval', 'is_active', 'created_at']
    search_fields = ['name', 'description']
    fields = [
        'name', 'description', 'price', 'interval', 'interval_count', 'trial_period_days',
        'photo_limit', 'video_limit', 'is_active', 'stripe_product_id', 'stripe_price_id',
        'created_at', 'updated_at',
    ]
    readonly_fields = ['stripe_product_id', 'stripe_price_id', 'created_at', 'updated_at']
    ordering = ['price']

@admin.register(Subscription)
class SubscriptionAdmin(admin.ModelAdmin):
    list_display = [
        'user', 'plan', 'status', 'cancel_at_period_end', 'current_period_start',
        'current_period_end', 'created_at'
    ]
    list_filter = ['status', 'plan', 'created_at']
    search_fields = ['user__email', 'user__username', 'stripe_subscription_id']
    readonly_fields = [
        'stripe_subscription_id', 'stripe_customer_id', 'start_date',
        'created_at', 'updated_at'
    ]
    ordering = ['-created_at']
    
    def get_queryset(self, request):
        return super().get_queryset(request).select_related('user', 'plan')

@admin.register(WebhookEvent)
class WebhookEventAdmin(admin.ModelAdmin):
    list_display = ['stripe_event_id', 'event_type', 'processed', 'created_at']
    list_filter = ['event_type', 'processed', 'created_at']
    search_fields = ['stripe_event_id', 'event_type']
    readonly_fields = ['stripe_event_id', 'event_type', 'processed', 'created_at']
    ordering = ['-created_at']
