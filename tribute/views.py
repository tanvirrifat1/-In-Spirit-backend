"""Tributes on a memorial.

Everyone who can open a memorial sees its candles, flowers and donations
(who gave and how much). Anyone may light one candle; flowers and
donations are for visitors, not the owner, and are paid with Stripe
Checkout (see payments.py). Only the owner sees the balance, delivery
addresses and withdraw requests, and decides what happens to flower money.

Writes answer with the whole tribute summary, like the family tree, except
buying and donating, which answer with the Stripe Checkout page to open.

Anyone may report a memorial as fake. The first report freezes its money
(no flowers, donations, flower decisions or withdrawals) until the owner
sends proof and an admin verifies it; a verified memorial can't be
reported again (see MemorialReview).
"""
from decimal import Decimal, InvalidOperation

import stripe
from django.db import IntegrityError, transaction
from django.db.models import Sum
from django.http import HttpResponse
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import status
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from memory.access import get_visible_person
from memory.models import Person

from . import payments
from notifications.notification_utils import notify_system_message

from .models import (
    MONEY_AUTO_APPROVE, PAID, approve_due_money_requests, is_frozen, Candle, Donation,
    FlowerItem, FlowerOrder, MemorialProof, MemorialReport, MemorialReview, PayoutAccount,
    WithdrawRequest,
)

MAX_FLOWERS = 100
MIN_DONATION = Decimal('1')
MAX_DONATION = Decimal('10000')
CENT = Decimal('0.01')
MAX_PROOF_FILES = 10
MAX_PROOF_SIZE = 15 * 1024 * 1024
# Proofs are documents or photos. Anything else (e.g. .html, .svg) could run
# script when an admin opens it from the same origin as the admin panel.
PROOF_EXTENSIONS = {'.pdf', '.jpg', '.jpeg', '.png', '.heic', '.heif', '.webp'}


def _is_allowed_proof(upload):
    """Extension on the whitelist and the content really is a PDF or an image."""
    import os
    ext = os.path.splitext(upload.name or '')[1].lower()
    if ext not in PROOF_EXTENSIONS:
        return False
    head = upload.read(16)
    upload.seek(0)
    return (
        head.startswith(b'%PDF-')
        or head.startswith(b'\xff\xd8\xff')                 # JPEG
        or head.startswith(b'\x89PNG\r\n\x1a\n')           # PNG
        or (head[:4] == b'RIFF' and head[8:12] == b'WEBP')  # WebP
        or (head[4:8] == b'ftyp' and head[8:12] in (        # HEIC / HEIF
            b'heic', b'heix', b'hevc', b'hevx', b'mif1', b'msf1', b'heim', b'heis'))
    )
FROZEN = (
    'This memorial was reported and is on hold until the family is verified.'
)


def _money(value):
    return str((value or Decimal('0')).quantize(CENT))


def _image(request, field):
    if not field:
        return None
    return request.build_absolute_uri(field.url) if request else field.url


def _user(request, user):
    if user is None:
        return {'id': None, 'name': 'Deleted user', 'username': None, 'profile_picture': None}
    return {
        'id': user.id,
        'name': user.name or user.username or '',
        'username': user.username,
        'profile_picture': _image(request, user.profile_photo),
    }


def _is_owner(user, person):
    return person.user_id is not None and person.user_id == user.id


def _error(message, code=status.HTTP_400_BAD_REQUEST, **extra):
    return Response({'error': message, **extra}, status=code)


def _frozen_error():
    return _error(FROZEN, status.HTTP_403_FORBIDDEN, reason='memorial_frozen')


def _stripe_error(e):
    return _error(getattr(e, 'user_message', None) or 'Stripe could not process this. Please try again.')


def _sum(qs, field):
    return qs.aggregate(s=Sum(field))['s'] or Decimal('0')


def paid_flowers(person):
    return person.flower_orders.filter(payment_status__in=PAID)


def paid_donations(person):
    return person.donations.filter(payment_status__in=PAID)


def payout_account_json(user):
    account = PayoutAccount.objects.filter(user=user).first()
    if account is None or account.status == 'demo':
        return None
    return {
        'provider': account.provider,
        'status': account.status,
        'connected_at': account.connected_at.isoformat(),
    }


def wallet(person):
    """Money the owner may withdraw: donations plus flower orders they chose
    to take as money, less Stripe's card fees, minus withdraw requests that
    weren't rejected."""
    donations = paid_donations(person)
    flowers = paid_flowers(person).filter(owner_choice='withdraw', money_status='approved')
    waiting = paid_flowers(person).filter(owner_choice='withdraw', money_status='requested')
    donation_net = _sum(donations, 'amount') - _sum(donations, 'stripe_fee')
    flower_net = _sum(flowers, 'total') - _sum(flowers, 'stripe_fee')
    fees = _sum(donations, 'stripe_fee') + _sum(flowers, 'stripe_fee')
    requested = _sum(person.withdraw_requests.exclude(status='rejected'), 'amount')
    paid = _sum(person.withdraw_requests.filter(status='paid'), 'amount')
    return {
        'donations': donation_net,
        'flower_money': flower_net,
        'fees': fees,
        # Flower money waiting for the admin (not withdrawable yet).
        'flower_money_waiting': _sum(waiting, 'total') - _sum(waiting, 'stripe_fee'),
        'requested': requested,
        'paid': paid,
        'balance': donation_net + flower_net - requested,
    }


def flower_json(request, flower):
    return {
        'id': flower.id,
        'name': flower.name,
        'description': flower.description,
        'price': _money(flower.price),
        'image': _image(request, flower.image),
    }


def review_json(user, person, owner):
    review = MemorialReview.objects.filter(person=person).first()
    state = review.status if review else 'open'
    has_reported = person.reports.filter(reporter=user).exists()
    data = {
        'status': state,
        'verified': state == 'verified',
        'frozen': review is not None and review.is_frozen,
        'has_reported': has_reported,
        'can_report': not owner and state != 'verified' and not has_reported,
    }
    if owner and review is not None:
        data.update({
            'reasons': sorted(set(person.reports.values_list('reason', flat=True))),
            'admin_note': review.admin_note,
            'proof_submitted_at': (
                review.proof_submitted_at.isoformat() if review.proof_submitted_at else None
            ),
        })
    return data


def summary(request, person):
    approve_due_money_requests()
    user = request.user
    owner = _is_owner(user, person)
    candles = person.candles.select_related('user')
    flowers = paid_flowers(person).select_related('user', 'flower')
    donations = paid_donations(person).select_related('user')

    def flower_order(o):
        data = {
            'id': o.id,
            'user': _user(request, o.user),
            'flower_name': o.flower_name,
            'flower_image': _image(request, o.flower.image) if o.flower else None,
            'quantity': o.quantity,
            'unit_price': _money(o.unit_price),
            'total': _money(o.total),
            'created_at': o.created_at.isoformat(),
        }
        if owner:
            auto_at = (
                o.money_requested_at + MONEY_AUTO_APPROVE
                if o.money_status == 'requested' and o.money_requested_at else None
            )
            data.update({
                'owner_choice': o.owner_choice,
                'money_status': o.money_status,
                'money_auto_approve_at': auto_at.isoformat() if auto_at else None,
                'delivery_address': o.delivery_address,
                'delivery_status': o.delivery_status,
            })
        return data

    data = {
        'memorial': person.id,
        'is_owner': owner,
        'review': review_json(user, person, owner),
        'has_lit_candle': candles.filter(user=user).exists(),
        'candle_count': candles.count(),
        'flower_count': flowers.aggregate(s=Sum('quantity'))['s'] or 0,
        'donation_count': donations.count(),
        'donation_total': _money(_sum(donations, 'amount')),
        'candles': [
            {'id': c.id, 'user': _user(request, c.user), 'created_at': c.created_at.isoformat()}
            for c in candles
        ],
        'flowers': [flower_order(o) for o in flowers],
        'donations': [
            {
                'id': d.id,
                'user': _user(request, d.user),
                'amount': _money(d.amount),
                'message': d.message,
                'created_at': d.created_at.isoformat(),
            }
            for d in donations
        ],
    }
    if owner:
        w = wallet(person)
        data['wallet'] = {k: _money(v) for k, v in w.items()}
        data['payout_account'] = payout_account_json(user)
        data['withdrawals'] = [
            {
                'id': r.id,
                'amount': _money(r.amount),
                'status': r.status,
                'note': r.note,
                'created_at': r.created_at.isoformat(),
            }
            for r in person.withdraw_requests.all()
        ]
    return data


def _amount(raw):
    try:
        value = Decimal(str(raw)).quantize(CENT)
    except (InvalidOperation, TypeError, ValueError):
        return None
    return value if value.is_finite() else None


def _checkout_response(request, record, name, unit_amount, quantity):
    try:
        session = payments.create_checkout(request, record, name, unit_amount, quantity)
    except stripe.error.StripeError as e:
        record.delete()
        return _stripe_error(e)
    return Response(
        {'checkout_url': session.url, 'session_id': session.id},
        status=status.HTTP_201_CREATED,
    )


class FlowerCatalogView(APIView):
    """GET /api/flowers/: flowers that can be bought."""
    permission_classes = [IsAuthenticated]

    def get(self, request):
        flowers = FlowerItem.objects.filter(is_active=True)
        return Response([flower_json(request, f) for f in flowers])


class TributeSummaryView(APIView):
    """GET /api/persons/{id}/tributes/"""
    permission_classes = [IsAuthenticated]

    def get(self, request, person_id):
        person = get_visible_person(request.user, person_id)
        return Response(summary(request, person))


class CandleView(APIView):
    """POST /api/persons/{id}/tributes/candle/: light your one candle."""
    permission_classes = [IsAuthenticated]

    def post(self, request, person_id):
        person = get_visible_person(request.user, person_id)
        try:
            with transaction.atomic():
                Candle.objects.create(person=person, user=request.user)
        except IntegrityError:
            return _error('You have already lit a candle for this memorial.')
        return Response(summary(request, person), status=status.HTTP_201_CREATED)


class FlowerOrderView(APIView):
    """POST /api/persons/{id}/tributes/flowers/ {flower, quantity}
    → {checkout_url, session_id}"""
    permission_classes = [IsAuthenticated]

    def post(self, request, person_id):
        person = get_visible_person(request.user, person_id)
        if _is_owner(request.user, person):
            return _error("You can't buy flowers for your own memorial.", status.HTTP_403_FORBIDDEN)
        if is_frozen(person):
            return _frozen_error()
        flower = FlowerItem.objects.filter(is_active=True, pk=request.data.get('flower')).first()
        if flower is None:
            return _error('Choose a flower.')
        try:
            quantity = int(request.data.get('quantity', 1))
        except (TypeError, ValueError):
            quantity = 0
        if not 1 <= quantity <= MAX_FLOWERS:
            return _error(f'Choose between 1 and {MAX_FLOWERS} flowers.')
        order = FlowerOrder.objects.create(
            person=person,
            user=request.user,
            flower=flower,
            flower_name=flower.name,
            unit_price=flower.price,
            quantity=quantity,
            total=flower.price * quantity,
        )
        return _checkout_response(
            request, order, f'{flower.name} for {person.full_name}', flower.price, quantity
        )


class DonationView(APIView):
    """POST /api/persons/{id}/tributes/donations/ {amount, message?}
    → {checkout_url, session_id}"""
    permission_classes = [IsAuthenticated]

    def post(self, request, person_id):
        person = get_visible_person(request.user, person_id)
        if _is_owner(request.user, person):
            return _error("You can't donate to your own memorial.", status.HTTP_403_FORBIDDEN)
        if is_frozen(person):
            return _frozen_error()
        amount = _amount(request.data.get('amount'))
        if amount is None or not MIN_DONATION <= amount <= MAX_DONATION:
            return _error(f'Enter an amount between ${MIN_DONATION} and ${MAX_DONATION}.')
        donation = Donation.objects.create(
            person=person,
            user=request.user,
            amount=amount,
            message=str(request.data.get('message') or '')[:255],
        )
        return _checkout_response(
            request, donation, f'Donation in memory of {person.full_name}', amount, 1
        )


class CheckoutConfirmView(APIView):
    """POST /api/tributes/checkout/confirm/ {session_id}

    Called when the app comes back from Checkout: checks the payment with
    Stripe and answers with the memorial's summary and `paid`."""
    permission_classes = [IsAuthenticated]

    def post(self, request):
        session_id = str(request.data.get('session_id') or '')
        if not session_id:
            return _error('Missing session_id.')
        try:
            record = payments.confirm_session(session_id, request.user)
        except stripe.error.StripeError as e:
            return _stripe_error(e)
        if record is None:
            return _error('Payment not found.', status.HTTP_404_NOT_FOUND)
        data = summary(request, record.person)
        data['paid'] = record.payment_status in PAID
        return Response(data)


class StripeReturnView(APIView):
    """GET /api/tributes/stripe/return/: where Stripe sends people back.
    The app's WebView stops before showing it."""
    permission_classes = [AllowAny]
    authentication_classes = []

    def get(self, request):
        return HttpResponse(
            '<html><body style="font-family:sans-serif;text-align:center;padding:40px">'
            '<p>You can close this page and go back to Inspirit.</p></body></html>'
        )


class FlowerOrderDecisionView(APIView):
    """POST /api/flower-orders/{id}/decide/ {choice: withdraw|delivery, address}

    The memorial owner decides once per paid order."""
    permission_classes = [IsAuthenticated]

    def post(self, request, pk):
        order = get_object_or_404(
            FlowerOrder.objects.select_related('person'),
            pk=pk, person__user=request.user, payment_status__in=PAID,
        )
        if is_frozen(order.person):
            return _frozen_error()
        if order.owner_choice != 'pending':
            return _error('You have already decided what to do with these flowers.')
        choice = request.data.get('choice')
        address = str(request.data.get('address') or '').strip()
        if choice == 'delivery':
            if not address:
                return _error('Enter the delivery address.')
            order.delivery_address = address[:1000]
            order.delivery_status = 'requested'
        elif choice == 'withdraw':
            # Needs the admin's approval (automatic after 24 hours).
            order.money_status = 'requested'
            order.money_requested_at = timezone.now()
            order.money_resolved_at = None
        else:
            return _error('Choose withdraw or delivery.')
        order.owner_choice = choice
        order.decided_at = timezone.now()
        order.save()
        return Response(summary(request, order.person))


class WithdrawRequestView(APIView):
    """POST /api/persons/{id}/tributes/withdrawals/ {amount}

    Transfers the amount to the owner's Stripe account. If the platform's
    Stripe balance isn't available yet, the request stays pending and is
    sent later (admin action)."""
    permission_classes = [IsAuthenticated]

    def post(self, request, person_id):
        person = get_visible_person(request.user, person_id)
        if not _is_owner(request.user, person):
            return _error('Only the memorial owner can withdraw.', status.HTTP_403_FORBIDDEN)
        if is_frozen(person):
            return _frozen_error()
        if not PayoutAccount.objects.filter(user=request.user, status='connected').exists():
            return _error(
                'Connect your withdraw account in Settings first.',
                reason='no_payout_account',
            )
        amount = _amount(request.data.get('amount'))
        approve_due_money_requests()
        with transaction.atomic():
            # Lock the memorial so two requests can't both spend the balance.
            Person.objects.select_for_update().get(pk=person.pk)
            balance = wallet(person)['balance']
            if amount is None or amount <= 0:
                return _error('Enter an amount to withdraw.')
            if amount > balance:
                return _error(f'You can withdraw up to ${_money(balance)}.')
            withdraw = WithdrawRequest.objects.create(person=person, owner=request.user, amount=amount)
        problem = payments.send_transfer(withdraw)
        data = summary(request, person)
        data['message'] = (
            f'${_money(amount)} was sent to your Stripe account.'
            if problem is None
            else f'Your request was saved. {problem}'
        )
        return Response(data, status=status.HTTP_201_CREATED)


def earnings(request):
    """The user's balance on every memorial they own, and their withdraw
    account."""
    approve_due_money_requests()
    memorials = []
    total = Decimal('0')
    for person in Person.objects.filter(user=request.user).order_by('full_name'):
        w = wallet(person)
        pending = paid_flowers(person).filter(owner_choice='pending').count()
        received = _sum(paid_donations(person), 'amount') + _sum(paid_flowers(person), 'total')
        if not received and not pending and not w['requested']:
            continue
        frozen = is_frozen(person)
        if not frozen:  # Frozen money can't be withdrawn.
            total += w['balance']
        memorials.append({
            'id': person.id,
            'full_name': person.full_name,
            'display_picture': _image(request, person.display_picture),
            'balance': _money(w['balance']),
            'received': _money(received),
            'pending_flower_orders': pending,
            'frozen': frozen,
        })
    return {
        'balance': _money(total),
        'payout_account': payout_account_json(request.user),
        'memorials': memorials,
    }


class EarningsView(APIView):
    """GET /api/tributes/earnings/ (re-checks an unfinished Stripe account)."""
    permission_classes = [IsAuthenticated]

    def get(self, request):
        account = PayoutAccount.objects.filter(user=request.user, status='pending').first()
        if account is not None:
            try:
                payments.refresh_account(account)
            except stripe.error.StripeError:
                pass  # Show the last known state.
        return Response(earnings(request))


class PayoutAccountView(APIView):
    """POST /api/tributes/payout-account/ → {onboarding_url, ...earnings}:
    the Stripe page where the owner sets up their account. DELETE forgets
    the account here (it stays in Stripe)."""
    permission_classes = [IsAuthenticated]

    def post(self, request):
        PayoutAccount.objects.filter(user=request.user, status='demo').delete()
        try:
            url = payments.start_onboarding(request)
        except stripe.error.StripeError as e:
            return _stripe_error(e)
        return Response({'onboarding_url': url, **earnings(request)})

    def delete(self, request):
        PayoutAccount.objects.filter(user=request.user).delete()
        return Response(earnings(request))


class PayoutDashboardView(APIView):
    """POST /api/tributes/payout-account/dashboard/ → {url}: the owner's
    Stripe Express dashboard (payouts, bank account)."""
    permission_classes = [IsAuthenticated]

    def post(self, request):
        account = PayoutAccount.objects.filter(user=request.user, status='connected').first()
        if account is None:
            return _error('Connect your withdraw account first.')
        try:
            return Response({'url': payments.dashboard_link(account)})
        except stripe.error.StripeError as e:
            return _stripe_error(e)


class MemorialReportView(APIView):
    """POST /api/persons/{id}/report/ {reason: fake|not_family|other, note?}

    Anyone but the owner, once. The first report freezes the memorial and
    asks the owner for proof. Verified memorials can't be reported."""
    permission_classes = [IsAuthenticated]

    def post(self, request, person_id):
        person = get_visible_person(request.user, person_id)
        if _is_owner(request.user, person):
            return _error("You can't report your own memorial.", status.HTTP_403_FORBIDDEN)
        reason = request.data.get('reason')
        if reason not in dict(MemorialReport.REASONS):
            return _error('Choose a reason.')
        note = str(request.data.get('note') or '').strip()[:2000]
        with transaction.atomic():
            Person.objects.select_for_update().get(pk=person.pk)
            review = MemorialReview.objects.filter(person=person).first()
            if review is not None and review.status == 'verified':
                return _error("This memorial's family is verified, so it can't be reported.")
            if person.reports.filter(reporter=request.user).exists():
                return _error('You have already reported this memorial.')
            MemorialReport.objects.create(
                person=person, reporter=request.user, reason=reason, note=note
            )
            newly_frozen = review is None
            if newly_frozen:
                MemorialReview.objects.create(person=person)
        if newly_frozen and person.user is not None:
            notify_system_message(
                person.user,
                'Your memorial was reported',
                f'Someone reported the memorial of {person.full_name}. Donations, '
                'flowers and withdrawals are on hold until you send proof that '
                'you are family.',
                extra_data={'action': 'memorial_reported', 'person_id': person.id},
            )
        data = summary(request, person)
        data['message'] = 'Thank you. We will review this memorial.'
        return Response(data, status=status.HTTP_201_CREATED)


class MemorialProofView(APIView):
    """POST /api/persons/{id}/verification/ multipart {note?, files[]}

    The owner of a frozen memorial sends proof that they are family (death
    certificate, obituary, photos...). An admin then verifies or rejects it."""
    permission_classes = [IsAuthenticated]

    def post(self, request, person_id):
        person = get_visible_person(request.user, person_id)
        if not _is_owner(request.user, person):
            return _error('Only the memorial owner can send proof.', status.HTTP_403_FORBIDDEN)
        review = MemorialReview.objects.filter(person=person).first()
        if review is None or review.status == 'verified':
            return _error('This memorial is not on hold.')
        if review.status == 'submitted':
            return _error('Your proof is already waiting for review.')
        files = request.FILES.getlist('files')
        if not files:
            return _error('Add at least one document or photo.')
        if len(files) > MAX_PROOF_FILES:
            return _error(f'Send at most {MAX_PROOF_FILES} files.')
        if any(f.size > MAX_PROOF_SIZE for f in files):
            return _error('Each file must be smaller than 15 MB.')
        if not all(_is_allowed_proof(f) for f in files):
            return _error('Proof must be PDF documents or photos (JPG, PNG, HEIC, WebP).')
        with transaction.atomic():
            for f in files:
                MemorialProof.objects.create(review=review, file=f)
            review.status = 'submitted'
            review.proof_note = str(request.data.get('note') or '').strip()[:2000]
            review.proof_submitted_at = timezone.now()
            review.admin_note = ''
            review.save()
        data = summary(request, person)
        data['message'] = 'Thank you. We will review your proof soon.'
        return Response(data, status=status.HTTP_201_CREATED)
