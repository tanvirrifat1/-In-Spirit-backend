"""Keeping plans and subscriptions in step with Stripe.

Plans: the admin sets name, price and interval; the Stripe product and
price are created here when a checkout needs them, so plans can be managed
without opening Stripe.

Subscriptions: every change (checkout, renewal, cancel, payment failure,
end) is copied from the Stripe subscription by sync_subscription, called
from the webhook, when the app returns from Checkout, and when a period
has ended without news from Stripe.
"""
import logging
from datetime import datetime, timezone as dt_timezone
from decimal import Decimal

import stripe
from django.conf import settings
from django.utils import timezone

from .models import Plan, Subscription

logger = logging.getLogger(__name__)

stripe.api_key = settings.STRIPE_SECRET_KEY
CURRENCY = getattr(settings, 'STRIPE_CURRENCY', 'usd') or 'usd'


def _cents(amount):
    return int((Decimal(amount) * 100).quantize(Decimal('1')))


def _price_matches(price, plan):
    recurring = price.get('recurring') or {}
    return (
        price.get('active')
        and price.get('unit_amount') == _cents(plan.price)
        and (price.get('currency') or '').lower() == CURRENCY.lower()
        and recurring.get('interval') == plan.interval
        and recurring.get('interval_count') == plan.interval_count
    )


def ensure_price(plan):
    """The Stripe price id for `plan`, creating the product and price when
    missing or when the plan's price or interval changed."""
    if plan.stripe_price_id:
        try:
            price = stripe.Price.retrieve(plan.stripe_price_id)
            if _price_matches(price, plan):
                return plan.stripe_price_id
        except stripe.error.InvalidRequestError:
            pass  # Unknown in this Stripe account: make a new one.
    product_id = plan.stripe_product_id
    if product_id:
        try:
            stripe.Product.modify(product_id, name=plan.name, active=True)
        except stripe.error.InvalidRequestError:
            product_id = ''
    if not product_id:
        product_id = stripe.Product.create(
            name=plan.name, metadata={'app': 'inspirit', 'plan_id': str(plan.id)}
        ).id
    price = stripe.Price.create(
        product=product_id,
        unit_amount=_cents(plan.price),
        currency=CURRENCY,
        recurring={'interval': plan.interval, 'interval_count': plan.interval_count},
        metadata={'app': 'inspirit', 'plan_id': str(plan.id)},
    )
    Plan.objects.filter(pk=plan.pk).update(stripe_product_id=product_id, stripe_price_id=price.id)
    plan.stripe_product_id, plan.stripe_price_id = product_id, price.id
    return price.id


def _dt(ts):
    return datetime.fromtimestamp(ts, tz=dt_timezone.utc) if ts else None


def _period(stripe_sub):
    """(start, end) of the current period. Newer Stripe API versions keep
    them on the subscription items instead of the subscription."""
    start, end = stripe_sub.get('current_period_start'), stripe_sub.get('current_period_end')
    if not end:
        items = (stripe_sub.get('items') or {}).get('data') or []
        if items:
            start, end = items[0].get('current_period_start'), items[0].get('current_period_end')
    return _dt(start), _dt(end)


def _plan_for(stripe_sub):
    meta = stripe_sub.get('metadata') or {}
    plan = Plan.objects.filter(pk=meta.get('plan_id')).first() if meta.get('plan_id') else None
    if plan is None:
        items = (stripe_sub.get('items') or {}).get('data') or []
        price_id = items[0]['price']['id'] if items else None
        plan = Plan.objects.filter(stripe_price_id=price_id).first() if price_id else None
    return plan


def sync_subscription(stripe_sub, user=None):
    """Copies a Stripe subscription into our Subscription row (made if
    needed) and updates the user's access. Returns the row, or None when
    it can't be matched to a user or plan."""
    from users.models import User

    row = Subscription.objects.filter(stripe_subscription_id=stripe_sub['id']).first()
    if user is None:
        user = row.user if row else None
    if user is None:
        user_id = (stripe_sub.get('metadata') or {}).get('user_id')
        user = User.objects.filter(pk=user_id).first() if user_id else None
    plan = (row.plan if row else None) or _plan_for(stripe_sub)
    if user is None or plan is None:
        logger.warning('Stripe subscription %s has no known user or plan', stripe_sub['id'])
        return None
    start, end = _period(stripe_sub)
    customer = stripe_sub.get('customer')
    values = {
        'user': user,
        'plan': plan,
        'stripe_customer_id': customer if isinstance(customer, str) else (customer or {}).get('id', ''),
        'status': stripe_sub.get('status') or 'incomplete',
        'current_period_start': start,
        'current_period_end': end,
        'trial_start': _dt(stripe_sub.get('trial_start')),
        'trial_end': _dt(stripe_sub.get('trial_end')),
        'cancel_at_period_end': bool(stripe_sub.get('cancel_at_period_end')),
        'canceled_at': _dt(stripe_sub.get('canceled_at')),
        'ended_at': _dt(stripe_sub.get('ended_at')),
        'end_date': _dt(stripe_sub.get('ended_at')) or _dt(stripe_sub.get('cancel_at')),
    }
    row, _ = Subscription.objects.update_or_create(
        stripe_subscription_id=stripe_sub['id'], defaults=values
    )
    from .access import sync_user_access
    sync_user_access(user)
    return row


def refresh(row):
    """Re-reads one subscription from Stripe. One Stripe doesn't know (for
    example made in another Stripe account) is marked ended. When Stripe
    can't be reached only updated_at changes, so it is retried later."""
    try:
        stripe_sub = stripe.Subscription.retrieve(row.stripe_subscription_id)
    except stripe.error.InvalidRequestError as e:
        logger.warning('Subscription %s unknown to Stripe, ending it: %s', row.stripe_subscription_id, e)
        Subscription.objects.filter(pk=row.pk).update(
            status='canceled', ended_at=timezone.now(), updated_at=timezone.now()
        )
        from .access import sync_user_access
        sync_user_access(row.user)
        return
    except stripe.error.StripeError as e:
        logger.warning('Could not refresh subscription %s: %s', row.stripe_subscription_id, e)
        Subscription.objects.filter(pk=row.pk).update(updated_at=timezone.now())
        return
    sync_subscription(stripe_sub, row.user)


def cancel_at_period_end(row):
    """Stops auto-renew; access continues until the period ends. No refund."""
    stripe_sub = stripe.Subscription.modify(row.stripe_subscription_id, cancel_at_period_end=True)
    return sync_subscription(stripe_sub, row.user)

