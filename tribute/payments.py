"""Stripe for tributes: Checkout for flowers and donations, Connect
(Express accounts) for memorial owners, and transfers for withdrawals.

Money is collected by the platform. Stripe's card fee is stored on each
order and deducted from what the owner can withdraw; the platform keeps no
fee of its own. Withdrawals are transfers from the platform's balance to
the owner's connected account; Stripe then pays them out to their bank.

Results are applied both when the app returns from a Stripe page (it asks
the backend to check) and from the webhook, so nothing depends on Stripe
being able to reach a development server. Both paths are idempotent.
"""
import logging
from decimal import Decimal

import stripe
from django.conf import settings
from django.db import transaction
from django.utils import timezone

from .models import Donation, FlowerOrder, PayoutAccount, WithdrawRequest

logger = logging.getLogger(__name__)

stripe.api_key = settings.STRIPE_SECRET_KEY
CURRENCY = getattr(settings, 'STRIPE_CURRENCY', 'usd') or 'usd'
CENT = Decimal('0.01')

# Pages Stripe sends the user back to. The app's WebView stops at these and
# never shows them; in a browser they just say the page can be closed.
RETURN_PATH = '/api/tributes/stripe/return/'


def to_cents(amount):
    return int((Decimal(amount) * 100).quantize(Decimal('1')))


def from_cents(cents):
    return (Decimal(cents or 0) / 100).quantize(CENT)


def return_url(request, result):
    return request.build_absolute_uri(f'{RETURN_PATH}?result={result}')


# --------------------------------------------------------------- checkout

def create_checkout(request, record, name, unit_amount, quantity):
    """A Checkout page paying for `record` (a pending FlowerOrder or
    Donation). Returns the session; its id is stored on the record."""
    kind = 'flower' if isinstance(record, FlowerOrder) else 'donation'
    session = stripe.checkout.Session.create(
        mode='payment',
        payment_method_types=['card'],
        line_items=[{
            'price_data': {
                'currency': CURRENCY,
                'unit_amount': to_cents(unit_amount),
                'product_data': {'name': name},
            },
            'quantity': quantity,
        }],
        customer_email=request.user.email or None,
        success_url=return_url(request, 'success') + '&session_id={CHECKOUT_SESSION_ID}',
        cancel_url=return_url(request, 'cancel'),
        metadata={
            'app': 'inspirit',
            'tribute': kind,
            'record_id': str(record.id),
            'memorial_id': str(record.person_id),
            'user_id': str(request.user.id),
        },
        payment_intent_data={'metadata': {'tribute': kind, 'record_id': str(record.id)}},
    )
    record.stripe_session_id = session.id
    record.save(update_fields=['stripe_session_id'])
    return session


def _record_for(session):
    meta = session.get('metadata') or {}
    model = {'flower': FlowerOrder, 'donation': Donation}.get(meta.get('tribute'))
    if model is None:
        return None
    return model.objects.filter(pk=meta.get('record_id'), stripe_session_id=session['id']).first()


def _card_fee(session):
    """Stripe's fee for the session's payment (0 if not known yet)."""
    if not session.get('payment_intent'):
        return Decimal('0')
    try:
        intent = stripe.PaymentIntent.retrieve(
            session['payment_intent'], expand=['latest_charge.balance_transaction']
        )
        bt = intent.latest_charge.balance_transaction
        return from_cents(bt.fee) if bt else Decimal('0')
    except Exception:  # The payment counts even if the fee lookup fails.
        logger.exception('Could not read the Stripe fee for %s', session.get('id'))
        return Decimal('0')


def fulfill_session(session):
    """Marks the order or donation behind a Checkout session as paid.
    Returns the record (or None if the session isn't a tribute)."""
    record = _record_for(session)
    if record is None:
        return None
    if record.payment_status == 'pending' and session.get('payment_status') == 'paid':
        fee = _card_fee(session)
        with transaction.atomic():
            locked = type(record).objects.select_for_update().get(pk=record.pk)
            if locked.payment_status == 'pending':
                locked.payment_status = 'paid'
                locked.stripe_fee = fee
                locked.stripe_payment_intent = session.get('payment_intent') or ''
                locked.save(update_fields=['payment_status', 'stripe_fee', 'stripe_payment_intent'])
            record = locked
    return record


def confirm_session(session_id, user):
    """Called when the app returns from Checkout."""
    session = stripe.checkout.Session.retrieve(session_id)
    if (session.get('metadata') or {}).get('user_id') != str(user.id):
        return None
    return fulfill_session(session)


# ---------------------------------------------------------------- connect

def _apply_account(account, stripe_account):
    ready = bool(stripe_account.get('payouts_enabled')) and (
        (stripe_account.get('capabilities') or {}).get('transfers') == 'active'
    )
    account.status = 'connected' if ready else 'pending'
    account.save(update_fields=['status'])
    return account


def start_onboarding(request):
    """Creates the user's Express account if needed and returns a Stripe
    onboarding link for it."""
    account = PayoutAccount.objects.filter(user=request.user).first()
    if account is None or not account.stripe_account_id:
        stripe_account = stripe.Account.create(
            type='express',
            email=request.user.email or None,
            capabilities={'transfers': {'requested': True}},
            business_type='individual',
            metadata={'app': 'inspirit', 'user_id': str(request.user.id)},
        )
        account, _ = PayoutAccount.objects.update_or_create(
            user=request.user,
            defaults={'stripe_account_id': stripe_account.id, 'status': 'pending', 'provider': 'stripe'},
        )
    link = stripe.AccountLink.create(
        account=account.stripe_account_id,
        refresh_url=return_url(request, 'refresh'),
        return_url=return_url(request, 'onboarded'),
        type='account_onboarding',
    )
    return link.url


def refresh_account(account):
    """Re-reads the account's state from Stripe."""
    if not account.stripe_account_id:
        return account
    return _apply_account(account, stripe.Account.retrieve(account.stripe_account_id))


def apply_account_update(stripe_account):
    """Webhook: account.updated."""
    account = PayoutAccount.objects.filter(stripe_account_id=stripe_account['id']).first()
    if account is not None:
        _apply_account(account, stripe_account)


def dashboard_link(account):
    """Link to the owner's Stripe Express dashboard (payouts, bank)."""
    return stripe.Account.create_login_link(account.stripe_account_id).url


# -------------------------------------------------------------- withdraws

def send_transfer(withdraw):
    """Pays a pending withdraw request into the owner's connected account.
    Returns an error message, or None when the transfer was made."""
    from .models import is_frozen
    if is_frozen(withdraw.person):
        withdraw.note = 'On hold: the memorial was reported.'
        withdraw.save(update_fields=['note'])
        return withdraw.note
    account = PayoutAccount.objects.filter(user=withdraw.owner, status='connected').first()
    if account is None:
        return 'Connect your withdraw account in Settings first.'
    try:
        transfer = stripe.Transfer.create(
            amount=to_cents(withdraw.amount),
            currency=CURRENCY,
            destination=account.stripe_account_id,
            metadata={'app': 'inspirit', 'withdraw_id': str(withdraw.id), 'memorial_id': str(withdraw.person_id)},
            idempotency_key=f'inspirit-withdraw-{withdraw.id}',
        )
    except stripe.error.StripeError as e:
        logger.warning('Transfer for withdraw %s failed: %s', withdraw.id, e)
        withdraw.note = 'Waiting for funds to become available.' if getattr(e, 'code', '') == 'balance_insufficient' else str(e.user_message or e)[:255]
        withdraw.save(update_fields=['note'])
        return withdraw.note
    withdraw.status = 'paid'
    withdraw.stripe_transfer_id = transfer.id
    withdraw.processed_at = timezone.now()
    withdraw.note = ''
    withdraw.save(update_fields=['status', 'stripe_transfer_id', 'processed_at', 'note'])
    return None


def handle_event(event):
    """Tribute events from the Stripe webhook. Returns True if handled."""
    obj = event['data']['object']
    if event['type'] in ('checkout.session.completed', 'checkout.session.async_payment_succeeded'):
        if (obj.get('metadata') or {}).get('tribute'):
            fulfill_session(obj)
            return True
    elif event['type'] == 'account.updated':
        apply_account_update(obj)
        return True
    return False
