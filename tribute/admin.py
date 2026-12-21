from django.contrib import admin
from django.utils import timezone
from django.utils.html import format_html, format_html_join

from notifications.notification_utils import notify_system_message

from .models import (
    Candle, Donation, FlowerItem, FlowerOrder, MemorialProof, MemorialReport, MemorialReview,
    PayoutAccount, WithdrawRequest,
)


@admin.register(FlowerItem)
class FlowerItemAdmin(admin.ModelAdmin):
    list_display = ('name', 'price', 'is_active', 'sort_order')
    list_editable = ('price', 'is_active', 'sort_order')
    search_fields = ('name',)


@admin.register(Candle)
class CandleAdmin(admin.ModelAdmin):
    list_display = ('person', 'user', 'created_at')
    raw_id_fields = ('person', 'user')


@admin.register(FlowerOrder)
class FlowerOrderAdmin(admin.ModelAdmin):
    list_display = (
        'id', 'person', 'user', 'flower_name', 'quantity', 'total',
        'payment_status', 'owner_choice', 'money_status', 'money_requested_at', 'delivery_status', 'created_at',
    )
    list_filter = ('money_status', 'owner_choice', 'delivery_status', 'payment_status')
    actions = ['approve_money', 'reject_money']

    @admin.action(description='Approve the money requests (adds to the balance)')
    def approve_money(self, request, queryset):
        n = queryset.filter(money_status='requested').update(
            money_status='approved', money_resolved_at=timezone.now()
        )
        self.message_user(request, f'{n} money request(s) approved.')

    @admin.action(description='Reject the money requests (owner chooses again)')
    def reject_money(self, request, queryset):
        n = queryset.filter(money_status='requested').update(
            money_status='rejected', owner_choice='pending', money_resolved_at=timezone.now()
        )
        self.message_user(request, f'{n} money request(s) rejected.')
    list_editable = ('delivery_status',)
    raw_id_fields = ('person', 'user', 'flower')
    search_fields = ('person__full_name', 'user__username', 'delivery_address')


@admin.register(Donation)
class DonationAdmin(admin.ModelAdmin):
    list_display = ('id', 'person', 'user', 'amount', 'stripe_fee', 'payment_status', 'created_at')
    list_filter = ('payment_status',)
    raw_id_fields = ('person', 'user')


@admin.register(WithdrawRequest)
class WithdrawRequestAdmin(admin.ModelAdmin):
    list_display = ('id', 'person', 'owner', 'amount', 'status', 'note', 'stripe_transfer_id', 'created_at', 'processed_at')
    list_filter = ('status',)
    list_editable = ('status',)
    raw_id_fields = ('person', 'owner')

    def save_model(self, request, obj, form, change):
        if obj.status != 'pending' and obj.processed_at is None:
            obj.processed_at = timezone.now()
        super().save_model(request, obj, form, change)

    actions = ['send_transfers']

    @admin.action(description='Send the Stripe transfer for pending requests')
    def send_transfers(self, request, queryset):
        from .payments import send_transfer
        sent = failed = 0
        for withdraw in queryset.filter(status='pending'):
            if send_transfer(withdraw) is None:
                sent += 1
            else:
                failed += 1
        self.message_user(request, f'{sent} sent, {failed} still pending (see their notes).')


@admin.register(PayoutAccount)
class PayoutAccountAdmin(admin.ModelAdmin):
    list_display = ('user', 'provider', 'status', 'stripe_account_id', 'connected_at')
    list_filter = ('status',)
    raw_id_fields = ('user',)


class MemorialProofInline(admin.TabularInline):
    model = MemorialProof
    extra = 0
    fields = ('file', 'created_at')
    readonly_fields = ('file', 'created_at')
    can_delete = False


def notify_review_decision(review):
    """Tells the owner a memorial review was verified or rejected."""
    owner = review.person.user
    if owner is None:
        return
    if review.status == 'verified':
        notify_system_message(
            owner, 'Your memorial is verified',
            f'The memorial of {review.person.full_name} is verified. Donations, '
            'flowers and withdrawals are open again.',
            extra_data={'action': 'memorial_verified', 'person_id': review.person_id},
        )
    elif review.status == 'rejected':
        notify_system_message(
            owner, 'Your proof was not accepted',
            review.admin_note or f'We could not verify the memorial of {review.person.full_name}. '
            'You can send other proof from the memorial page.',
            extra_data={'action': 'memorial_rejected', 'person_id': review.person_id},
        )


@admin.register(MemorialReview)
class MemorialReviewAdmin(admin.ModelAdmin):
    """Reported memorials. Open one to see the reports and the owner's
    proof, then verify (unfreezes it for good) or reject (stays frozen;
    refund or delete the memorial by hand if it is fake)."""
    list_display = ('person', 'owner', 'status', 'report_count', 'proof_submitted_at', 'created_at')
    list_filter = ('status',)
    search_fields = ('person__full_name', 'person__user__username', 'person__user__email')
    raw_id_fields = ('person',)
    readonly_fields = ('owner', 'reports', 'proof_note', 'proof_submitted_at', 'decided_at', 'created_at')
    fields = (
        'person', 'owner', 'status', 'reports', 'proof_note', 'proof_submitted_at',
        'admin_note', 'decided_at', 'created_at',
    )
    inlines = [MemorialProofInline]
    actions = ['verify', 'reject']

    @admin.display(description='Owner')
    def owner(self, obj):
        return obj.person.user

    @admin.display(description='Reports')
    def report_count(self, obj):
        return obj.person.reports.count()

    @admin.display(description='Reports')
    def reports(self, obj):
        return format_html_join(
            '', '<p><b>{}</b> ({}): {}</p>',
            ((r.reporter, r.get_reason_display(), r.note or '-') for r in obj.person.reports.select_related('reporter')),
        ) or '-'

    def _notify(self, review):
        notify_review_decision(review)

    def _decide(self, request, queryset, new_status):
        n = 0
        for review in queryset.exclude(status=new_status).select_related('person__user'):
            review.status = new_status
            review.decided_at = timezone.now()
            review.save(update_fields=['status', 'decided_at'])
            self._notify(review)
            n += 1
        return n

    @admin.action(description='Verify (unfreeze; it can no longer be reported)')
    def verify(self, request, queryset):
        self.message_user(request, f'{self._decide(request, queryset, "verified")} memorial(s) verified.')

    @admin.action(description='Reject the proof (stays frozen)')
    def reject(self, request, queryset):
        self.message_user(request, f'{self._decide(request, queryset, "rejected")} proof(s) rejected.')

    def save_model(self, request, obj, form, change):
        changed = change and 'status' in form.changed_data
        if changed:
            obj.decided_at = timezone.now()
        super().save_model(request, obj, form, change)
        if changed:
            self._notify(obj)


@admin.register(MemorialReport)
class MemorialReportAdmin(admin.ModelAdmin):
    list_display = ('person', 'reporter', 'reason', 'created_at')
    list_filter = ('reason',)
    search_fields = ('person__full_name', 'reporter__username', 'note')
    raw_id_fields = ('person', 'reporter')
