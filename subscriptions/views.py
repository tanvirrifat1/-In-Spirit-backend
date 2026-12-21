import os
from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework.permissions import IsAuthenticated, AllowAny
from rest_framework.decorators import permission_classes
from django.views.decorators.csrf import csrf_exempt
from django.utils.decorators import method_decorator
from django.http import HttpResponse
from django.shortcuts import get_object_or_404
from .models import Plan, Subscription, WebhookEvent
from .serializers import PlanSerializer, SubscriptionSerializer, SubscriptionCreateSerializer
from .access import current_subscription, sync_user_access, trial_available, usage
from . import stripe_sync
import json
import logging
from datetime import datetime

import stripe
from django.conf import settings
from rest_framework import status

stripe.api_key = settings.STRIPE_SECRET_KEY
STRIPE_WEBHOOK_SECRET = settings.STRIPE_WEBHOOK_SECRET
# Signing secret of a second endpoint that receives events from connected
# accounts (Stripe Connect); each endpoint has its own secret.
STRIPE_CONNECT_WEBHOOK_SECRET = getattr(settings, 'STRIPE_CONNECT_WEBHOOK_SECRET', '')

logger = logging.getLogger(__name__)

def plan_json(plan, user=None):
    data = PlanSerializer(plan).data
    data['trial_available'] = bool(plan.trial_period_days) and trial_available(user)
    return data


def subscription_json(sub):
    plan = sub.plan
    return {
        'id': sub.id,
        'plan': plan_json(plan, sub.user),
        'status': sub.status,
        'is_trial': sub.status == 'trialing',
        'cancel_at_period_end': sub.cancel_at_period_end,
        # Auto-renew is on until the user cancels.
        'auto_renew': not sub.cancel_at_period_end,
        'current_period_start': sub.current_period_start,
        'current_period_end': sub.current_period_end,
        'trial_end': sub.trial_end,
        'canceled_at': sub.canceled_at,
    }


def status_json(user):
    """The user's subscription, plan limits and usage."""
    sub = current_subscription(user)
    used = usage(user)
    plan = sub.plan if sub else None
    return {
        'is_subscribed': sub is not None or user.is_staff,
        'subscription': subscription_json(sub) if sub else None,
        'trial_available': trial_available(user),
        'usage': {
            'photos': used['photos'],
            'videos': used['videos'],
            'photo_limit': plan.photo_limit if plan else 0,
            'video_limit': plan.video_limit if plan else 0,
        },
    }


class PlanListView(APIView):
    """GET /api/plans/: the plans on sale (managed in the admin), cheapest
    first. `trial_available` tells a logged-in user whether they still get
    the plan's free trial."""
    permission_classes = [AllowAny]

    def get(self, request):
        plans = Plan.objects.filter(is_active=True)
        return Response([plan_json(p, request.user) for p in plans])


class CurrentSubscriptionView(APIView):
    """GET /api/subscriptions/current/: what the user has now."""
    permission_classes = [IsAuthenticated]

    def get(self, request):
        return Response(status_json(request.user))


def _customer_id(user):
    customer_id = user.stripe_customer_id
    if customer_id:
        try:
            customer = stripe.Customer.retrieve(customer_id)
            if not customer.get('deleted'):
                return customer_id
        except stripe.error.InvalidRequestError:
            pass
    customer = stripe.Customer.create(
        email=user.email,
        name=user.name or user.username or '',
        metadata={'user_id': str(user.id)},
    )
    user.stripe_customer_id = customer.id
    user.save(update_fields=['stripe_customer_id'])
    return customer.id


class CreateSubscriptionView(APIView):
    """POST /api/create-subscription/ {plan_id} → {checkout_url, session_id}

    Stripe Checkout for a plan. The plan's free trial is added when the
    user hasn't had one yet. Renews automatically until cancelled."""
    permission_classes = [IsAuthenticated]

    def post(self, request):
        from tribute.payments import return_url

        plan = Plan.objects.filter(pk=request.data.get('plan_id'), is_active=True).first()
        if plan is None:
            return Response({'error': 'Choose a plan.'}, status=status.HTTP_400_BAD_REQUEST)
        current = current_subscription(request.user)
        if current is not None:
            return Response({
                'error': 'You already have a subscription.',
                'subscription': subscription_json(current),
            }, status=status.HTTP_400_BAD_REQUEST)
        try:
            price_id = stripe_sync.ensure_price(plan)
            metadata = {'app': 'inspirit', 'user_id': str(request.user.id), 'plan_id': str(plan.id)}
            subscription_data = {'metadata': metadata}
            trial = plan.trial_period_days if trial_available(request.user) else None
            if trial:
                subscription_data['trial_period_days'] = trial
            session = stripe.checkout.Session.create(
                customer=_customer_id(request.user),
                mode='subscription',
                line_items=[{'price': price_id, 'quantity': 1}],
                subscription_data=subscription_data,
                success_url=return_url(request, 'success') + '&session_id={CHECKOUT_SESSION_ID}',
                cancel_url=return_url(request, 'cancel'),
                metadata={**metadata, 'subscription': 'plan'},
            )
        except stripe.error.StripeError as e:
            logger.error('Stripe error creating checkout: %s', e)
            return Response(
                {'error': getattr(e, 'user_message', None) or 'Stripe could not start the payment.'},
                status=status.HTTP_400_BAD_REQUEST,
            )
        return Response({
            'checkout_url': session.url,
            'session_id': session.id,
            'trial_days': trial or 0,
        })


class ConfirmSubscriptionView(APIView):
    """POST /api/subscriptions/confirm/ {session_id}

    Called when the app comes back from Checkout: reads the result from
    Stripe (so it works without a reachable webhook) and answers with the
    status, like GET /subscriptions/current/."""
    permission_classes = [IsAuthenticated]

    def post(self, request):
        session_id = str(request.data.get('session_id') or '')
        if not session_id:
            return Response({'error': 'Missing session_id.'}, status=status.HTTP_400_BAD_REQUEST)
        try:
            session = stripe.checkout.Session.retrieve(session_id, expand=['subscription'])
        except stripe.error.StripeError as e:
            return Response({'error': getattr(e, 'user_message', None) or str(e)}, status=status.HTTP_400_BAD_REQUEST)
        if (session.get('metadata') or {}).get('user_id') != str(request.user.id):
            return Response({'error': 'Checkout not found.'}, status=status.HTTP_404_NOT_FOUND)
        if session.get('subscription'):
            stripe_sync.sync_subscription(session['subscription'], request.user)
        return Response(status_json(request.user))


class SubscriptionListView(APIView):
    """List user's subscriptions"""
    permission_classes = [IsAuthenticated]

    def get(self, request):
        subscriptions = Subscription.objects.filter(user=request.user)
        serializer = SubscriptionSerializer(subscriptions, many=True)
        return Response(serializer.data)


class SubscriptionDetailView(APIView):
    """GET a subscription; DELETE cancels it.

    Cancelling turns off auto-renew today; the plan stays active until the
    end of the paid (or trial) period, then ends. Payments aren't refunded."""
    permission_classes = [IsAuthenticated]

    def get_object(self, pk, user):
        return get_object_or_404(Subscription, pk=pk, user=user)

    def get(self, request, pk):
        subscription = self.get_object(pk, request.user)
        serializer = SubscriptionSerializer(subscription)
        return Response(serializer.data)

    def delete(self, request, pk):
        subscription = self.get_object(pk, request.user)
        if subscription.status not in ('active', 'trialing', 'past_due'):
            return Response({'error': 'This subscription has already ended.'}, status=status.HTTP_400_BAD_REQUEST)
        if subscription.cancel_at_period_end:
            return Response({'error': 'This subscription is already cancelled.'}, status=status.HTTP_400_BAD_REQUEST)
        try:
            stripe_sync.cancel_at_period_end(subscription)
        except stripe.error.StripeError as e:
            logger.error('Stripe error cancelling subscription: %s', e)
            return Response(
                {'error': getattr(e, 'user_message', None) or 'Could not cancel. Please try again.'},
                status=status.HTTP_400_BAD_REQUEST,
            )
        data = status_json(request.user)
        end = subscription.current_period_end
        data['message'] = (
            f"Auto-renew is off. Your plan stays active until {end:%B %-d, %Y}."
            if end else 'Auto-renew is off.'
        )
        return Response(data)


class CheckoutSessionView(APIView):
    """Get checkout session details"""
    permission_classes = [IsAuthenticated]

    def get(self, request):
        session_id = request.query_params.get('session_id')
        if not session_id:
            return Response({'error': 'session_id is required.'}, status=status.HTTP_400_BAD_REQUEST)

        try:
            session = stripe.checkout.Session.retrieve(session_id)
            owner_id = (session.get('metadata') or {}).get('user_id')
            if owner_id != str(request.user.id):
                return Response({'error': 'Checkout session not found.'}, status=status.HTTP_404_NOT_FOUND)
            return Response({
                'session': {
                    'id': session.id,
                    'status': session.status,
                    'payment_status': session.payment_status,
                    'customer_email': session.customer_details.email if session.customer_details else None,
                    'amount_total': session.amount_total,
                    'currency': session.currency
                }
            })
        except stripe.error.StripeError as e:
            return Response({'error': str(e)}, status=status.HTTP_400_BAD_REQUEST)

@method_decorator(csrf_exempt, name='dispatch')
class StripeWebhookView(APIView):
    """Handle Stripe webhooks"""
    permission_classes = []  # Webhooks don't use authentication
    throttle_classes = []  # Stripe bursts events; the signature is the guard

    def post(self, request):
        payload = request.body
        sig_header = request.META.get('HTTP_STRIPE_SIGNATURE')
        
        if not STRIPE_WEBHOOK_SECRET:
            logger.error("Stripe webhook secret not configured")
            return HttpResponse(status=400)
        
        event = None
        for secret in filter(None, [STRIPE_WEBHOOK_SECRET, STRIPE_CONNECT_WEBHOOK_SECRET]):
            try:
                event = stripe.Webhook.construct_event(payload, sig_header, secret)
                break
            except ValueError:
                logger.error("Invalid payload in webhook")
                return HttpResponse(status=400)
            except stripe.error.SignatureVerificationError:
                continue
        if event is None:
            logger.error("Invalid signature in webhook")
            return HttpResponse(status=400)

        # Check if we've already processed this event
        webhook_event, created = WebhookEvent.objects.get_or_create(
            stripe_event_id=event['id'],
            defaults={
                'event_type': event['type'],
                'processed': False
            }
        )
        
        if not created and webhook_event.processed:
            logger.info(f"Event {event['id']} already processed")
            return HttpResponse(status=200)

        # Handle the event
        try:
            # Memorial tributes (flowers, donations, Connect accounts).
            from tribute.payments import handle_event as handle_tribute_event
            if handle_tribute_event(event):
                pass
            elif event['type'] == 'checkout.session.completed':
                self._handle_checkout_session_completed(event['data']['object'])
            elif event['type'] == 'customer.subscription.created':
                self._handle_subscription_created(event['data']['object'])
            elif event['type'] == 'customer.subscription.updated':
                self._handle_subscription_updated(event['data']['object'])
            elif event['type'] == 'customer.subscription.deleted':
                self._handle_subscription_deleted(event['data']['object'])
            elif event['type'] == 'invoice.payment_succeeded':
                self._handle_invoice_payment_succeeded(event['data']['object'])
            elif event['type'] == 'invoice.payment_failed':
                self._handle_invoice_payment_failed(event['data']['object'])
            elif event['type'] == 'payment_intent.created':
                self._handle_payment_intent_created(event['data']['object'])
            elif event['type'] == 'invoice.created':
                self._handle_invoice_created(event['data']['object'])
            elif event['type'] == 'invoice.finalized':
                self._handle_invoice_finalized(event['data']['object'])
            else:
                logger.info(f"Unhandled event type: {event['type']}")
            
            # Mark event as processed
            webhook_event.processed = True
            webhook_event.save()
        
        except Exception as e:
            logger.error(f"Error handling webhook: {str(e)}")
            return HttpResponse(status=500)
        
        return HttpResponse(status=200)
    
    def _handle_checkout_session_completed(self, session):
        if session.get('subscription'):
            stripe_sync.sync_subscription(stripe.Subscription.retrieve(session['subscription']))

    def _handle_subscription_created(self, subscription):
        stripe_sync.sync_subscription(subscription)

    def _handle_subscription_updated(self, subscription):
        stripe_sync.sync_subscription(subscription)

    def _handle_subscription_deleted(self, subscription):
        stripe_sync.sync_subscription(subscription)

    def _invoice_subscription(self, invoice):
        sub_id = invoice.get('subscription')
        if not sub_id:  # Newer API versions: under parent.subscription_details.
            sub_id = ((invoice.get('parent') or {}).get('subscription_details') or {}).get('subscription')
        if sub_id:
            stripe_sync.sync_subscription(stripe.Subscription.retrieve(sub_id))

    def _handle_invoice_payment_succeeded(self, invoice):
        self._invoice_subscription(invoice)

    def _handle_invoice_payment_failed(self, invoice):
        self._invoice_subscription(invoice)

    def _handle_payment_intent_created(self, payment_intent):
        pass

    def _handle_invoice_created(self, invoice):
        pass

    def _handle_invoice_finalized(self, invoice):
        pass
