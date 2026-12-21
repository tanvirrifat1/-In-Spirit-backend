"""Tributes left on a memorial: candles, flowers and donations.

Flowers and donations are paid with Stripe Checkout: they are saved as
'pending' and become 'paid' once Stripe confirms. Rows from before Stripe
was connected are 'demo' and count as paid.
"""
from datetime import timedelta

from django.conf import settings
from django.db import models

from memory.models import Person

PAYMENT_STATUSES = [
    ('pending', 'Waiting for payment'),
    ('paid', 'Paid'),
    ('demo', 'Demo (no real payment)'),
]
PAID = ('paid', 'demo')

# A flower money request nobody approved or rejected is approved after this.
MONEY_AUTO_APPROVE = timedelta(hours=24)


class FlowerItem(models.Model):
    """A flower people can buy for a memorial (managed in the admin)."""
    name = models.CharField(max_length=100)
    description = models.CharField(max_length=255, blank=True)
    price = models.DecimalField(max_digits=8, decimal_places=2)
    image = models.ImageField(upload_to='flowers/', null=True, blank=True)
    is_active = models.BooleanField(default=True)
    sort_order = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['sort_order', 'id']

    def __str__(self):
        return f'{self.name} (${self.price})'


class Candle(models.Model):
    """A candle lit on a memorial; one per user per memorial."""
    person = models.ForeignKey(Person, on_delete=models.CASCADE, related_name='candles')
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='candles')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']
        constraints = [
            models.UniqueConstraint(fields=['person', 'user'], name='one_candle_per_user'),
        ]

    def __str__(self):
        return f'Candle by {self.user} for {self.person}'


class FlowerOrder(models.Model):
    """Flowers bought for a memorial. The memorial's owner then chooses
    whether to withdraw the money (and buy flowers themselves) or have the
    platform deliver them to an address."""
    CHOICES = [
        ('pending', 'Waiting for the owner'),
        ('withdraw', 'Owner withdraws the money'),
        ('delivery', 'Platform delivers'),
    ]
    DELIVERY_STATUSES = [
        ('requested', 'Requested'),
        ('sent', 'Sent'),
        ('delivered', 'Delivered'),
    ]
    MONEY_STATUSES = [
        ('requested', 'Waiting for approval'),
        ('approved', 'Approved'),
        ('rejected', 'Rejected'),
    ]

    person = models.ForeignKey(Person, on_delete=models.CASCADE, related_name='flower_orders')
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name='flower_orders'
    )
    flower = models.ForeignKey(FlowerItem, on_delete=models.SET_NULL, null=True, blank=True)
    # Copied at purchase so later catalog edits don't change past orders.
    flower_name = models.CharField(max_length=100)
    unit_price = models.DecimalField(max_digits=8, decimal_places=2)
    quantity = models.PositiveIntegerField()
    total = models.DecimalField(max_digits=10, decimal_places=2)
    payment_status = models.CharField(max_length=10, choices=PAYMENT_STATUSES, default='pending')
    stripe_session_id = models.CharField(max_length=255, blank=True, db_index=True)
    stripe_payment_intent = models.CharField(max_length=255, blank=True)
    # Stripe's card fee; deducted from what the memorial owner receives.
    stripe_fee = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    owner_choice = models.CharField(max_length=10, choices=CHOICES, default='pending')
    delivery_address = models.TextField(blank=True)
    delivery_status = models.CharField(max_length=10, choices=DELIVERY_STATUSES, blank=True)
    decided_at = models.DateTimeField(null=True, blank=True)
    # Taking the money needs the admin's approval; requests nobody handles
    # are approved after MONEY_AUTO_APPROVE (see approve_due_money_requests).
    money_status = models.CharField(max_length=10, choices=MONEY_STATUSES, blank=True)
    money_requested_at = models.DateTimeField(null=True, blank=True)
    money_resolved_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f'{self.quantity} x {self.flower_name} for {self.person}'


class Donation(models.Model):
    person = models.ForeignKey(Person, on_delete=models.CASCADE, related_name='donations')
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name='donations'
    )
    amount = models.DecimalField(max_digits=10, decimal_places=2)
    message = models.CharField(max_length=255, blank=True)
    payment_status = models.CharField(max_length=10, choices=PAYMENT_STATUSES, default='pending')
    stripe_session_id = models.CharField(max_length=255, blank=True, db_index=True)
    stripe_payment_intent = models.CharField(max_length=255, blank=True)
    # Stripe's card fee; deducted from what the memorial owner receives.
    stripe_fee = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f'${self.amount} for {self.person}'


class WithdrawRequest(models.Model):
    """The memorial owner asking to be paid their balance. Processed by
    hand in the admin until Stripe payouts exist."""
    STATUSES = [('pending', 'Pending'), ('paid', 'Paid'), ('rejected', 'Rejected')]

    person = models.ForeignKey(Person, on_delete=models.CASCADE, related_name='withdraw_requests')
    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='withdraw_requests'
    )
    amount = models.DecimalField(max_digits=10, decimal_places=2)
    status = models.CharField(max_length=10, choices=STATUSES, default='pending')
    note = models.CharField(max_length=255, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    processed_at = models.DateTimeField(null=True, blank=True)
    stripe_transfer_id = models.CharField(max_length=255, blank=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f'Withdraw ${self.amount} ({self.status}) for {self.person}'


class PayoutAccount(models.Model):
    """Where a user's withdrawals are paid: their Stripe Express account.
    'pending' until Stripe onboarding is finished and payouts are enabled.
    'demo' rows are from before Stripe and can't receive money."""
    STATUSES = [
        ('pending', 'Onboarding not finished'),
        ('connected', 'Connected'),
        ('demo', 'Demo (no real account)'),
    ]

    user = models.OneToOneField(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='payout_account'
    )
    provider = models.CharField(max_length=20, default='stripe')
    stripe_account_id = models.CharField(max_length=255, blank=True)
    status = models.CharField(max_length=10, choices=STATUSES, default='pending')
    connected_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f'{self.provider} payout account of {self.user} ({self.status})'


def approve_due_money_requests():
    """Approves flower money requests older than MONEY_AUTO_APPROVE. Runs
    whenever balances are read, and from the `approve_flower_money`
    command (cron) so it also happens when nobody opens the app."""
    from django.utils import timezone
    now = timezone.now()
    return FlowerOrder.objects.filter(
        money_status='requested', money_requested_at__lte=now - MONEY_AUTO_APPROVE
    ).update(money_status='approved', money_resolved_at=now)


def _proof_path(instance, filename):
    """Unguessable name: proof documents are personal and media is public."""
    import os
    import uuid
    ext = os.path.splitext(filename)[1].lower()[:10]
    return f'memorial_proofs/{uuid.uuid4().hex}{ext}'


class MemorialReview(models.Model):
    """Trust state of a memorial that was reported.

    A memorial without a review is open. The first report freezes it: no
    donations, flowers or withdrawals until the owner sends proof that
    they are family and an admin verifies it. A verified memorial can't be
    reported again. A rejected one stays frozen; the owner may send new
    proof and the admin decides what else happens (refunds, removal)."""
    STATUSES = [
        ('frozen', 'Frozen, waiting for proof'),
        ('submitted', 'Proof sent, waiting for review'),
        ('verified', 'Verified'),
        ('rejected', 'Proof rejected'),
    ]

    person = models.OneToOneField(Person, on_delete=models.CASCADE, related_name='review')
    status = models.CharField(max_length=10, choices=STATUSES, default='frozen')
    proof_note = models.TextField(blank=True)
    proof_submitted_at = models.DateTimeField(null=True, blank=True)
    # Shown to the owner when the proof is rejected.
    admin_note = models.CharField(max_length=255, blank=True)
    decided_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f'{self.person} ({self.get_status_display()})'

    @property
    def is_frozen(self):
        return self.status != 'verified'


class MemorialProof(models.Model):
    """A document the owner sent to prove they are family."""
    review = models.ForeignKey(MemorialReview, on_delete=models.CASCADE, related_name='proofs')
    file = models.FileField(upload_to=_proof_path)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f'Proof for {self.review.person}'


class MemorialReport(models.Model):
    """Someone saying a memorial is fake or not made by family."""
    REASONS = [
        ('fake', 'This memorial is fake'),
        ('not_family', 'The creator is not family'),
        ('other', 'Something else'),
    ]

    person = models.ForeignKey(Person, on_delete=models.CASCADE, related_name='reports')
    reporter = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='memorial_reports'
    )
    reason = models.CharField(max_length=20, choices=REASONS)
    note = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']
        constraints = [
            models.UniqueConstraint(fields=['person', 'reporter'], name='one_report_per_user'),
        ]

    def __str__(self):
        return f'{self.reporter} reported {self.person} ({self.reason})'


def is_frozen(person):
    review = MemorialReview.objects.filter(person=person).first()
    return review is not None and review.is_frozen
