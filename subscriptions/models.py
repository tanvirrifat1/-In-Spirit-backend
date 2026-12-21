from django.db import models
from users.models import User

class Plan(models.Model):
    name = models.CharField(max_length=100)
    description = models.TextField(blank=True)
    stripe_price_id = models.CharField(max_length=100, blank=True, editable=False)
    price = models.DecimalField(max_digits=10, decimal_places=2)
    interval = models.CharField(max_length=20, choices=[
        ('month', 'Monthly'),
        ('year', 'Yearly'),
        ('week', 'Weekly'),
        ('day', 'Daily')
    ], default='month')
    interval_count = models.PositiveIntegerField(default=1)
    trial_period_days = models.PositiveIntegerField(
        null=True, blank=True,
        help_text='Free days before the first charge. Each account gets one trial only.',
    )
    # Upload limits: photos and videos the subscriber may have at once on
    # posts, memories and events. Empty = unlimited.
    photo_limit = models.PositiveIntegerField(null=True, blank=True, help_text='Empty = unlimited.')
    video_limit = models.PositiveIntegerField(null=True, blank=True, help_text='Empty = unlimited.')
    is_active = models.BooleanField(default=True, help_text='Inactive plans are hidden from the app.')
    # Stripe product/price; created automatically from price and interval
    # (see subscriptions/stripe_sync.py). Changing either makes a new price.
    stripe_product_id = models.CharField(max_length=100, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['price']

    @classmethod
    def from_db(cls, db, field_names, values):
        plan = super().from_db(db, field_names, values)
        plan._billing = (plan.__dict__.get('price'), plan.__dict__.get('interval'), plan.__dict__.get('interval_count'))
        return plan

    def save(self, *args, **kwargs):
        # Stripe prices can't change: a new price or interval needs a new
        # Stripe price, made on the next checkout. Existing subscribers keep
        # paying their old price.
        billing = (self.price, self.interval, self.interval_count)
        old = getattr(self, '_billing', None)
        if self.pk and old is not None and tuple(str(v) for v in billing) != tuple(str(v) for v in old):
            self.stripe_price_id = ''
        super().save(*args, **kwargs)
        self._billing = billing

    def __str__(self):
        return f"{self.name} - ${self.price}/{self.interval}"

class Subscription(models.Model):
    STATUS_CHOICES = [
        ('incomplete', 'Incomplete'),
        ('incomplete_expired', 'Incomplete Expired'),
        ('trialing', 'Trialing'),
        ('active', 'Active'),
        ('past_due', 'Past Due'),
        ('canceled', 'Canceled'),
        ('unpaid', 'Unpaid'),
        ('paused', 'Paused'),
    ]
    
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='subscriptions')
    plan = models.ForeignKey(Plan, on_delete=models.CASCADE)
    stripe_subscription_id = models.CharField(max_length=100, unique=True)
    stripe_customer_id = models.CharField(max_length=100, blank=True)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='incomplete')
    current_period_start = models.DateTimeField(null=True, blank=True)
    current_period_end = models.DateTimeField(null=True, blank=True)
    trial_start = models.DateTimeField(null=True, blank=True)
    trial_end = models.DateTimeField(null=True, blank=True)
    # Cancelled by the user: no more renewals, access until current_period_end.
    cancel_at_period_end = models.BooleanField(default=False)
    canceled_at = models.DateTimeField(null=True, blank=True)
    ended_at = models.DateTimeField(null=True, blank=True)
    start_date = models.DateTimeField(auto_now_add=True)
    end_date = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f"{self.user.username} - {self.plan.name} ({self.status})"
    
    @property
    def is_active(self):
        """Check if subscription is in an active state"""
        return self.status in ['active', 'trialing']
    
    @property
    def is_past_due(self):
        """Check if subscription is past due"""
        return self.status == 'past_due'

class WebhookEvent(models.Model):
    """Track processed webhook events to prevent duplicates"""
    stripe_event_id = models.CharField(max_length=100, unique=True)
    event_type = models.CharField(max_length=50)
    processed = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    
    def __str__(self):
        return f"{self.event_type} - {self.stripe_event_id}"