"""API for the admin dashboard (the Next.js app in admin-dashboard/).

Every endpoint is staff only and lives under /api/admin/. Actions reuse the
same helpers as the app and the Django admin, so a decision made here has
the same effect (and sends the same notifications) as one made there.
"""
import logging
import os
from datetime import timedelta
from decimal import Decimal

from django.db import transaction
from django.db.models import Count, Exists, OuterRef, Q, Sum
from django.utils import timezone
from rest_framework import permissions, status
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView
from rest_framework_simplejwt.token_blacklist.models import BlacklistedToken, OutstandingToken

from event.models import Event
from memory.models import Memory, Person
from notifications.models import FCMDevice
from notifications.notification_utils import notify_multiple_users, notify_system_message
from pages.models import AppPage
from post.access import published_q
from post.models import Comment, Post, Report
from subscriptions.access import ACCESS_STATUSES
from subscriptions.models import Plan, Subscription, WebhookEvent
from tribute.admin import notify_review_decision
from tribute.models import (
    PAID, Donation, FlowerItem, FlowerOrder, MemorialReport, MemorialReview, PayoutAccount,
    WithdrawRequest,
)
from tribute.views import wallet
from users.models import OTP, BlockedUser, Feedback, FriendRequest, User, UserReport

logger = logging.getLogger(__name__)


class AdminAPIView(APIView):
    permission_classes = [permissions.IsAuthenticated, permissions.IsAdminUser]


def _error(message, code=status.HTTP_400_BAD_REQUEST):
    return Response({'error': message}, status=code)


def _money(value):
    return float(value or 0)


def _name(user):
    if user is None:
        return 'Deleted user'
    return user.name or user.username or user.email


def _photo(request, field):
    return request.build_absolute_uri(field.url) if field else None


def _sum(qs, field):
    return qs.aggregate(s=Sum(field))['s'] or Decimal('0')


def _sign_out_everywhere(user):
    for token in OutstandingToken.objects.filter(user=user):
        BlacklistedToken.objects.get_or_create(token=token)


def _suspend(user):
    if user.is_staff:
        return 'Staff accounts can’t be suspended here.'
    user.is_active = False
    user.save(update_fields=['is_active'])
    _sign_out_everywhere(user)
    return None


# ----------------------------------------------------------------- overview

def _activity(limit=8):
    """Latest things people did, newest first, from several tables."""
    items = []
    for p in Post.objects.filter(published_q()).select_related('user').order_by('-created_at')[:limit]:
        items.append((p.created_at, _name(p.user), 'Shared a post', 'Feed'))
    for c in Comment.objects.select_related('user').order_by('-created_at')[:limit]:
        text = (c.text[:40] + '…') if len(c.text) > 40 else c.text
        items.append((c.created_at, _name(c.user), f'Commented: “{text}”', 'Feed'))
    for m in Memory.objects.select_related('user', 'person').order_by('-id')[:limit]:
        when = getattr(m, 'created_at', None)
        if when:
            items.append((when, _name(m.user), f'Shared a memory on {m.person.full_name}', 'Memorials'))
    for o in FlowerOrder.objects.select_related('user', 'person').order_by('-created_at')[:limit]:
        items.append((o.created_at, _name(o.user), f'Ordered {o.quantity} {o.flower_name} for {o.person.full_name}', 'Tributes'))
    for d in Donation.objects.select_related('user', 'person').order_by('-created_at')[:limit]:
        items.append((d.created_at, _name(d.user), f'Donated ${d.amount:.0f} to {d.person.full_name}', 'Tributes'))
    for e in Event.objects.select_related('user').order_by('-id')[:limit]:
        when = getattr(e, 'created_at', None)
        if when:
            items.append((when, _name(e.user), f'Created the event “{e.title}”', 'Events'))
    for f in FriendRequest.objects.select_related('sender', 'receiver').order_by('-id')[:limit]:
        when = getattr(f, 'created_at', None)
        if when:
            items.append((when, _name(f.sender), f'Sent a friend request to {_name(f.receiver)}', 'Friends'))
    items.sort(key=lambda i: i[0], reverse=True)
    return [
        {'who': who, 'what': what, 'where': where, 'when': when.isoformat()}
        for when, who, what, where in items[:limit]
    ]


def _redis_ok():
    try:
        import redis
        from django.conf import settings
        redis.Redis.from_url(settings.REDIS_URL, socket_timeout=1).ping()
        return True
    except Exception:
        return False


class OverviewView(AdminAPIView):
    def get(self, request):
        now = timezone.now()
        members = User.objects.filter(is_staff=False)
        donations = Donation.objects.filter(payment_status__in=PAID)
        flowers = FlowerOrder.objects.filter(payment_status__in=PAID)
        active_subs = Subscription.objects.filter(status__in=ACCESS_STATUSES)
        open_post_reports = Report.objects.filter(status=Report.Status.PENDING).count()
        open_user_reports = UserReport.objects.filter(is_reviewed=False).count()
        reviews_waiting = MemorialReview.objects.filter(status='submitted').count()
        frozen = MemorialReview.objects.filter(status='frozen').count()
        orders_waiting = flowers.filter(owner_choice='pending').count()
        money_requests = flowers.filter(money_status='requested').count()
        deliveries = flowers.filter(owner_choice='delivery').exclude(delivery_status='delivered').count()
        withdraws = WithdrawRequest.objects.filter(status='pending')
        owners_balance = sum((wallet(p)['balance'] for p in Person.objects.filter(
            Q(donations__payment_status__in=PAID) | Q(flower_orders__payment_status__in=PAID)).distinct()),
            Decimal('0'))
        scheduled = Post.objects.filter(scheduled_date__isnull=False).filter(
            Q(scheduled_date__gt=now.date())
            | Q(scheduled_date=now.date(), scheduled_time__gt=now.time())
        ).count()

        return Response({
            'stats': {
                'members': members.count(),
                'members_this_week': members.filter(date_joined__gte=now - timedelta(days=7)).count(),
                'subscribers': active_subs.values('user').distinct().count(),
                'active_plans': Plan.objects.filter(is_active=True).count(),
                'memorials': Person.objects.count(),
                'memories': Memory.objects.count(),
                'posts': Post.objects.count(),
                'events': Event.objects.count(),
                'scheduled_posts': scheduled,
                'donated': _money(_sum(donations, 'amount')),
                'flowers': _money(_sum(flowers, 'total')),
                'open_reports': {
                    'posts': open_post_reports,
                    'users': open_user_reports,
                    'memorials': reviews_waiting + frozen,
                },
            },
            'attention': {
                'orders_waiting_owner': orders_waiting,
                'money_requests': money_requests,
                'deliveries': deliveries,
                'post_reports': open_post_reports,
                'user_reports': open_user_reports,
                'reviews_waiting': reviews_waiting,
                'withdraw_requests': withdraws.count(),
                'withdraw_total': _money(_sum(withdraws, 'amount')),
                'owners_balance': _money(owners_balance),
            },
            'health': {
                'database': True,
                'redis': _redis_ok(),
                'push_devices': FCMDevice.objects.filter(is_active=True).count(),
                'webhook_events': WebhookEvent.objects.count(),
                'maps_key_set': bool(os.getenv('GOOGLE_MAPS_API_KEY')),
            },
            'activity': _activity(),
            'me': {'name': _name(request.user), 'email': request.user.email,
                   'is_superuser': request.user.is_superuser},
        })


# -------------------------------------------------------------------- users

def _user_json(request, u, tributes):
    if u.is_staff:
        plan = 'Staff'
    elif u.has_sub:
        plan = 'Subscriber'
    else:
        plan = 'Free'
    return {
        'id': u.id,
        'name': _name(u),
        'username': u.username or '',
        'email': u.email,
        'photo': _photo(request, u.profile_photo),
        'about': u.about or '',
        'joined': u.date_joined.isoformat(),
        'last_login': u.last_login.isoformat() if u.last_login else None,
        'plan': plan,
        'is_active': u.is_active,
        'is_staff': u.is_staff,
        'is_superuser': u.is_superuser,
        'is_verified': u.is_verified,
        'posts': u.n_posts,
        'memorials': u.n_memorials,
        'memories': u.n_memories,
        'tributes': _money(tributes.get(u.id, 0)),
        'blocked_by': u.n_blocked_by,
        'blocks': u.n_blocks,
        'reports_against': u.n_reports,
    }


def _users_queryset():
    subscribed = Subscription.objects.filter(status__in=ACCESS_STATUSES, user=OuterRef('pk'))
    return User.objects.annotate(
        n_posts=Count('posts', distinct=True),
        n_memorials=Count('persons', distinct=True),
        n_memories=Count('memory', distinct=True),
        n_blocked_by=Count('blocked_by_users', distinct=True),
        n_blocks=Count('blocked_users', distinct=True),
        n_reports=Count('user_reports_received', filter=Q(user_reports_received__is_reviewed=False), distinct=True),
    ).annotate(has_sub=Exists(subscribed)).order_by('-date_joined')


def _tributes_by_user():
    totals = {}
    for row in FlowerOrder.objects.filter(payment_status__in=PAID).values('user').annotate(s=Sum('total')):
        totals[row['user']] = totals.get(row['user'], 0) + row['s']
    for row in Donation.objects.filter(payment_status__in=PAID).values('user').annotate(s=Sum('amount')):
        totals[row['user']] = totals.get(row['user'], 0) + row['s']
    return totals


class UserListView(AdminAPIView):
    def get(self, request):
        tributes = _tributes_by_user()
        return Response({'users': [_user_json(request, u, tributes) for u in _users_queryset()]})


class UserDetailView(AdminAPIView):
    def get(self, request, pk):
        user = _users_queryset().filter(pk=pk).first()
        if user is None:
            return _error('User not found.', status.HTTP_404_NOT_FOUND)
        return Response({'user': _user_json(request, user, _tributes_by_user())})

    def delete(self, request, pk):
        from users.views import _cancel_stripe_subscriptions, _files_owned_by
        user = User.objects.filter(pk=pk).first()
        if user is None:
            return _error('User not found.', status.HTTP_404_NOT_FOUND)
        if user.is_staff:
            return _error('Staff accounts can’t be deleted here.')
        try:
            _cancel_stripe_subscriptions(user)
        except Exception as e:
            logger.error(f'Admin delete: could not cancel subscription for user {user.pk}: {e}')
            return _error('Their subscription could not be cancelled, so the account was not deleted.')
        files = _files_owned_by(user)
        with transaction.atomic():
            _sign_out_everywhere(user)
            user.delete()

            def remove_files():
                for storage, name in files:
                    try:
                        storage.delete(name)
                    except Exception as e:
                        logger.warning(f'Admin delete: could not remove {name}: {e}')
            transaction.on_commit(remove_files)
        return Response({'message': 'Account deleted.'})


class UserActionView(AdminAPIView):
    """POST /admin/users/<id>/<action>/: suspend, restore or reset-password."""

    def post(self, request, pk, action):
        user = User.objects.filter(pk=pk).first()
        if user is None:
            return _error('User not found.', status.HTTP_404_NOT_FOUND)

        if action == 'suspend':
            problem = _suspend(user)
            if problem:
                return _error(problem)
            return Response({'message': f'{_name(user)} is suspended and signed out.'})

        if action == 'restore':
            user.is_active = True
            user.save(update_fields=['is_active'])
            return Response({'message': f'{_name(user)} can sign in again.'})

        if action == 'reset-password':
            from users.views import send_code_email
            OTP.objects.filter(email__iexact=user.email).delete()
            otp = OTP(email=user.email, password='')
            code = otp.generate_otp()
            if not send_code_email('reset', code, user.email):
                otp.delete()
                return _error('The email could not be sent. Check the email settings.', status.HTTP_503_SERVICE_UNAVAILABLE)
            return Response({'message': f'A reset code was emailed to {user.email}.'})

        return _error('Unknown action.', status.HTTP_404_NOT_FOUND)


# --------------------------------------------------------------- moderation

def _post_report_json(request, r):
    post = r.post
    return {
        'id': r.id,
        'reason': r.get_complaint_type_display(),
        'details': r.details,
        'status': r.status,
        'reporter': _name(r.user),
        'created_at': r.created_at.isoformat(),
        'post': {
            'id': post.id,
            'content': post.content,
            'author_id': post.user_id,
            'author': _name(post.user),
            'author_photo': _photo(request, post.user.profile_photo) if post.user else None,
            'memorial': post.memorial.full_name if post.memorial_id else None,
            'reactions': post.react_count,
            'comments': post.comments.count() if hasattr(post, 'comments') else 0,
            'created_at': post.created_at.isoformat(),
        },
    }


def _user_report_json(request, r):
    return {
        'id': r.id,
        'reason': r.get_reason_display(),
        'details': r.details,
        'status': 'reviewed' if r.is_reviewed else 'pending',
        'reporter': _name(r.reporter),
        'reported_user_id': r.reported_user_id,
        'reported_user': _name(r.reported_user),
        'reported_user_photo': _photo(request, r.reported_user.profile_photo),
        'reported_user_active': r.reported_user.is_active,
        'created_at': r.created_at.isoformat(),
    }


def _review_json(request, review):
    person = review.person
    return {
        'id': review.id,
        'status': review.status,
        'memorial_id': person.id,
        'memorial': person.full_name,
        'owner': _name(person.user),
        'proof_note': review.proof_note,
        'proof_submitted_at': review.proof_submitted_at.isoformat() if review.proof_submitted_at else None,
        'admin_note': review.admin_note,
        'created_at': review.created_at.isoformat(),
        'proofs': [_photo(request, p.file) for p in review.proofs.all()],
        'reports': [
            {'reporter': _name(r.reporter), 'reason': r.get_reason_display(), 'note': r.note,
             'created_at': r.created_at.isoformat()}
            for r in person.reports.select_related('reporter')
        ],
    }


class ReportListView(AdminAPIView):
    def get(self, request):
        posts = Report.objects.select_related('user', 'post__user', 'post__memorial')
        users = UserReport.objects.select_related('reporter', 'reported_user')
        reviews = MemorialReview.objects.select_related('person__user').prefetch_related('proofs').order_by('-created_at')
        return Response({
            'posts': [_post_report_json(request, r) for r in posts],
            'users': [_user_report_json(request, r) for r in users],
            'memorials': [_review_json(request, r) for r in reviews],
        })


class PostReportActionView(AdminAPIView):
    """POST /admin/reports/posts/<id>/ {action: dismiss | warn | remove | suspend}"""

    def post(self, request, pk):
        report = Report.objects.select_related('post__user').filter(pk=pk).first()
        if report is None:
            return _error('Report not found.', status.HTTP_404_NOT_FOUND)
        action = request.data.get('action')
        post = report.post
        author = post.user

        if action == 'dismiss':
            report.status = Report.Status.DISMISSED
            report.save(update_fields=['status'])
            return Response({'message': 'Report dismissed. The post stays up.'})

        if action == 'warn':
            Report.objects.filter(post=post, status=Report.Status.PENDING).update(status=Report.Status.REVIEWED)
            if author:
                notify_system_message(
                    author, 'About one of your posts',
                    'A post of yours was reported. Please keep posts respectful and only share '
                    'what you have the right to share.',
                    extra_data={'action': 'post_warning', 'post_id': post.id},
                )
            return Response({'message': 'The author was warned. The post stays up.'})

        if action == 'remove':
            if author:
                notify_system_message(
                    author, 'Your post was removed',
                    'A post of yours was removed because it broke the community rules.',
                    extra_data={'action': 'post_removed'},
                )
            post.delete()  # its reports go with it
            return Response({'message': 'The post was removed.'})

        if action == 'suspend':
            if author is None:
                return _error('The author no longer exists.')
            problem = _suspend(author)
            if problem:
                return _error(problem)
            Report.objects.filter(post=post, status=Report.Status.PENDING).update(status=Report.Status.REVIEWED)
            return Response({'message': f'{_name(author)} is suspended.'})

        return _error('Unknown action.')


class UserReportActionView(AdminAPIView):
    """POST /admin/reports/users/<id>/ {action: dismiss | suspend}"""

    def post(self, request, pk):
        report = UserReport.objects.select_related('reported_user').filter(pk=pk).first()
        if report is None:
            return _error('Report not found.', status.HTTP_404_NOT_FOUND)
        action = request.data.get('action')
        if action == 'suspend':
            problem = _suspend(report.reported_user)
            if problem:
                return _error(problem)
        elif action != 'dismiss':
            return _error('Unknown action.')
        report.is_reviewed = True
        report.save(update_fields=['is_reviewed'])
        if action == 'suspend':
            return Response({'message': f'{_name(report.reported_user)} is suspended.'})
        return Response({'message': 'Report closed.'})


class ReviewActionView(AdminAPIView):
    """POST /admin/reviews/<id>/ {action: verify | reject, note?}"""

    def post(self, request, pk):
        review = MemorialReview.objects.select_related('person__user').filter(pk=pk).first()
        if review is None:
            return _error('Review not found.', status.HTTP_404_NOT_FOUND)
        action = request.data.get('action')
        if action not in ('verify', 'reject'):
            return _error('Unknown action.')
        review.status = 'verified' if action == 'verify' else 'rejected'
        review.admin_note = str(request.data.get('note', ''))[:255]
        review.decided_at = timezone.now()
        review.save(update_fields=['status', 'admin_note', 'decided_at'])
        notify_review_decision(review)
        if action == 'verify':
            return Response({'message': f'{review.person.full_name} is verified and open again.'})
        return Response({'message': 'Proof rejected. The memorial stays frozen.'})


# ----------------------------------------------------------------- payments

def _order_json(o):
    return {
        'id': o.id,
        'memorial': o.person.full_name,
        'memorial_id': o.person_id,
        'from': _name(o.user),
        'flower': o.flower_name,
        'quantity': o.quantity,
        'total': _money(o.total),
        'payment_status': o.payment_status,
        'owner_choice': o.owner_choice,
        'delivery_address': o.delivery_address,
        'delivery_status': o.delivery_status,
        'money_status': o.money_status,
        'created_at': o.created_at.isoformat(),
    }


class PaymentsView(AdminAPIView):
    def get(self, request):
        orders = FlowerOrder.objects.filter(payment_status__in=PAID).select_related('person', 'user').order_by('-created_at')
        donations = Donation.objects.filter(payment_status__in=PAID).select_related('person', 'user').order_by('-created_at')
        withdraws = WithdrawRequest.objects.select_related('person', 'owner').order_by('-created_at')
        people = Person.objects.filter(
            Q(donations__payment_status__in=PAID) | Q(flower_orders__payment_status__in=PAID)
        ).select_related('user').distinct()
        accounts = {a.user_id: a.status for a in PayoutAccount.objects.all()}
        active = Subscription.objects.filter(status__in=ACCESS_STATUSES).select_related('plan')
        monthly = Decimal('0')
        for sub in active:
            plan = sub.plan
            months = {'month': 1, 'year': 12, 'week': Decimal('0.25'), 'day': Decimal(1) / 30}.get(plan.interval, 1)
            monthly += plan.price / (Decimal(months) * plan.interval_count)

        return Response({
            'orders': [_order_json(o) for o in orders],
            'donations': [
                {'id': d.id, 'memorial': d.person.full_name, 'from': _name(d.user), 'message': d.message,
                 'amount': _money(d.amount), 'created_at': d.created_at.isoformat()}
                for d in donations
            ],
            'withdraws': [
                {'id': w.id, 'memorial': w.person.full_name, 'owner': _name(w.owner), 'amount': _money(w.amount),
                 'status': w.status, 'note': w.note, 'created_at': w.created_at.isoformat(),
                 'processed_at': w.processed_at.isoformat() if w.processed_at else None}
                for w in withdraws
            ],
            'balances': [
                {'memorial': p.full_name, 'owner': _name(p.user),
                 'balance': _money(wallet(p)['balance']),
                 'account': accounts.get(p.user_id) if p.user_id else None}
                for p in people
            ],
            'subscriptions': {
                'active': active.count(),
                'monthly_revenue': _money(round(monthly, 2)),
                'webhook_events': WebhookEvent.objects.count(),
                'failed_payments': Subscription.objects.filter(status__in=('past_due', 'unpaid')).count(),
            },
        })


class OrderActionView(AdminAPIView):
    """POST /admin/orders/<id>/ {action: approve_money | reject_money | sent | delivered}"""

    def post(self, request, pk):
        order = FlowerOrder.objects.select_related('person').filter(pk=pk).first()
        if order is None:
            return _error('Order not found.', status.HTTP_404_NOT_FOUND)
        action = request.data.get('action')
        now = timezone.now()

        if action in ('approve_money', 'reject_money'):
            if order.money_status != 'requested':
                return _error('This order has no money request waiting.')
            if action == 'approve_money':
                order.money_status = 'approved'
            else:
                order.money_status = 'rejected'
                order.owner_choice = 'pending'
            order.money_resolved_at = now
            order.save(update_fields=['money_status', 'owner_choice', 'money_resolved_at'])
            return Response({'message': 'Money request approved.' if action == 'approve_money'
                             else 'Money request rejected. The owner chooses again.',
                             'order': _order_json(order)})

        if action in ('sent', 'delivered'):
            if order.owner_choice != 'delivery':
                return _error('The owner hasn’t asked for delivery.')
            order.delivery_status = action
            order.save(update_fields=['delivery_status'])
            return Response({'message': f'Marked as {action}.', 'order': _order_json(order)})

        return _error('Unknown action.')


class WithdrawActionView(AdminAPIView):
    """POST /admin/withdraws/<id>/ {action: transfer | paid | reject, note?}"""

    def post(self, request, pk):
        withdraw = WithdrawRequest.objects.select_related('person', 'owner').filter(pk=pk).first()
        if withdraw is None:
            return _error('Withdraw request not found.', status.HTTP_404_NOT_FOUND)
        if withdraw.status != 'pending':
            return _error('This request was already handled.')
        action = request.data.get('action')

        if action == 'transfer':
            from tribute.payments import send_transfer
            problem = send_transfer(withdraw)
            if problem:
                return _error(problem)
            return Response({'message': 'Stripe transfer sent.'})

        if action in ('paid', 'reject'):
            withdraw.status = 'paid' if action == 'paid' else 'rejected'
            withdraw.note = str(request.data.get('note', withdraw.note))[:255]
            withdraw.processed_at = timezone.now()
            withdraw.save(update_fields=['status', 'note', 'processed_at'])
            notify_system_message(
                withdraw.owner,
                'Your withdrawal was paid' if action == 'paid' else 'Your withdrawal was not approved',
                f'${withdraw.amount} from the memorial of {withdraw.person.full_name}.'
                + (f' {withdraw.note}' if action == 'reject' and withdraw.note else ''),
                extra_data={'action': 'withdraw_' + withdraw.status, 'person_id': withdraw.person_id},
            )
            return Response({'message': 'Marked as paid.' if action == 'paid' else 'Request rejected.'})

        return _error('Unknown action.')


# ------------------------------------------------------------------ content

def _plan_json(p):
    return {
        'id': p.id, 'name': p.name, 'description': p.description, 'price': _money(p.price),
        'interval': p.interval, 'interval_count': p.interval_count,
        'photo_limit': p.photo_limit, 'video_limit': p.video_limit, 'is_active': p.is_active,
        'subscribers': p.subscription_set.filter(status__in=ACCESS_STATUSES).count(),
    }


def _flower_json(request, f):
    return {
        'id': f.id, 'name': f.name, 'description': f.description, 'price': _money(f.price),
        'image': _photo(request, f.image), 'is_active': f.is_active, 'sort_order': f.sort_order,
        'orders': f.flowerorder_set.count(),
    }


class ContentView(AdminAPIView):
    def get(self, request):
        return Response({
            'plans': [_plan_json(p) for p in Plan.objects.all()],
            'flowers': [_flower_json(request, f) for f in FlowerItem.objects.order_by('sort_order', 'id')],
            'pages': [
                {'slug': p.slug, 'title': p.title, 'body': p.body, 'updated_at': p.updated_at.isoformat()}
                for p in AppPage.objects.all()
            ],
            'feedback': [
                {'id': f.id, 'from': _name(f.user), 'email': f.user.email, 'message': f.message,
                 'is_reviewed': f.is_reviewed, 'created_at': f.created_at.isoformat()}
                for f in Feedback.objects.select_related('user')
            ],
            'team': [
                {'id': u.id, 'name': _name(u), 'email': u.email, 'is_superuser': u.is_superuser,
                 'photo': _photo(request, u.profile_photo)}
                for u in User.objects.filter(is_staff=True).order_by('-is_superuser', 'id')
            ],
            'audiences': {
                'all': User.objects.filter(is_active=True, is_staff=False).count(),
                'subscribers': User.objects.filter(
                    is_active=True, is_staff=False,
                    subscriptions__status__in=ACCESS_STATUSES).distinct().count(),
            },
            'me': {'id': request.user.id, 'is_superuser': request.user.is_superuser},
        })


def _positive_or_none(value, field):
    if value in (None, ''):
        return None
    try:
        number = int(value)
    except (TypeError, ValueError):
        raise ValueError(f'{field} must be a whole number.')
    if number < 0:
        raise ValueError(f'{field} can’t be negative.')
    return number


class PlanDetailView(AdminAPIView):
    def patch(self, request, pk):
        plan = Plan.objects.filter(pk=pk).first()
        if plan is None:
            return _error('Plan not found.', status.HTTP_404_NOT_FOUND)
        data = request.data
        try:
            if 'name' in data:
                if not str(data['name']).strip():
                    raise ValueError('The plan needs a name.')
                plan.name = str(data['name']).strip()[:100]
            if 'description' in data:
                plan.description = str(data['description'])
            if 'price' in data:
                price = Decimal(str(data['price']))
                if price <= 0:
                    raise ValueError('The price must be more than 0.')
                plan.price = price
            for field in ('photo_limit', 'video_limit'):
                if field in data:
                    setattr(plan, field, _positive_or_none(data[field], field.replace('_', ' ').capitalize()))
            if 'is_active' in data:
                plan.is_active = bool(data['is_active'])
        except (ValueError, ArithmeticError) as e:
            return _error(str(e) if isinstance(e, ValueError) and str(e) else 'Check the values.')
        plan.save()  # a new price makes a new Stripe price on the next checkout
        return Response({'plan': _plan_json(plan)})


def _apply_flower(flower, data):
    if 'name' in data:
        if not str(data['name']).strip():
            raise ValueError('The flower needs a name.')
        flower.name = str(data['name']).strip()[:100]
    if 'description' in data:
        flower.description = str(data['description'])[:255]
    if 'price' in data:
        try:
            price = Decimal(str(data['price']))
        except ArithmeticError:
            raise ValueError('Enter a price.')
        if price <= 0:
            raise ValueError('The price must be more than 0.')
        flower.price = price
    if 'is_active' in data:
        flower.is_active = str(data['is_active']).lower() in ('true', '1', 'on')
    if 'image' in data and hasattr(data['image'], 'read'):
        flower.image = data['image']


class FlowerListView(AdminAPIView):
    def post(self, request):
        flower = FlowerItem(sort_order=(FlowerItem.objects.count() + 1))
        try:
            if 'name' not in request.data or 'price' not in request.data:
                raise ValueError('Enter a name and a price.')
            _apply_flower(flower, request.data)
        except ValueError as e:
            return _error(str(e))
        flower.save()
        return Response({'flower': _flower_json(request, flower)}, status=status.HTTP_201_CREATED)


class FlowerDetailView(AdminAPIView):
    def patch(self, request, pk):
        flower = FlowerItem.objects.filter(pk=pk).first()
        if flower is None:
            return _error('Flower not found.', status.HTTP_404_NOT_FOUND)
        try:
            _apply_flower(flower, request.data)
        except ValueError as e:
            return _error(str(e))
        flower.save()
        return Response({'flower': _flower_json(request, flower)})

    def delete(self, request, pk):
        flower = FlowerItem.objects.filter(pk=pk).first()
        if flower is None:
            return _error('Flower not found.', status.HTTP_404_NOT_FOUND)
        # Past orders keep the flower's name and price (FlowerOrder.flower is
        # SET_NULL); they only lose the picture.
        name = flower.name
        image = flower.image.name if flower.image else ''
        storage = flower.image.storage if flower.image else None
        with transaction.atomic():
            flower.delete()

            def remove_image():
                try:
                    storage.delete(image)
                except Exception as e:
                    logger.warning(f'Flower delete: could not remove {image}: {e}')
            if image:
                transaction.on_commit(remove_image)
        return Response({'message': f'{name} was deleted.'})


class PageDetailView(AdminAPIView):
    def put(self, request, slug):
        page = AppPage.objects.filter(slug=slug).first()
        if page is None:
            return _error('Page not found.', status.HTTP_404_NOT_FOUND)
        title = str(request.data.get('title', '')).strip()
        body = str(request.data.get('body', '')).strip()
        if not title or not body:
            return _error('The page needs a title and some text.')
        page.title = title[:100]
        page.body = body
        page.save()
        return Response({'page': {'slug': page.slug, 'title': page.title, 'body': page.body,
                                  'updated_at': page.updated_at.isoformat()}})


class FeedbackDetailView(AdminAPIView):
    def patch(self, request, pk):
        updated = Feedback.objects.filter(pk=pk).update(is_reviewed=bool(request.data.get('is_reviewed', True)))
        if not updated:
            return _error('Feedback not found.', status.HTTP_404_NOT_FOUND)
        return Response({'message': 'Saved.'})


class BroadcastView(AdminAPIView):
    """POST /admin/broadcast/ {audience: all | subscribers | free, title, message}
    Saves a system notification for each person and sends it as a push."""

    def post(self, request):
        audience = request.data.get('audience', 'all')
        title = str(request.data.get('title', '')).strip()
        message = str(request.data.get('message', '')).strip()
        if not title or not message:
            return _error('Write a title and a message.')
        if len(title) > 255:
            return _error('The title is too long.')
        people = User.objects.filter(is_active=True, is_staff=False)
        subscribed = Subscription.objects.filter(status__in=ACCESS_STATUSES).values('user')
        if audience == 'subscribers':
            people = people.filter(id__in=subscribed)
        elif audience == 'free':
            people = people.exclude(id__in=subscribed)
        elif audience != 'all':
            return _error('Unknown audience.')
        people = list(people)
        notify_multiple_users(people, 'system', title, message, extra_data={'action': 'announcement'})
        return Response({'message': f'Sent to {len(people)} {"person" if len(people) == 1 else "people"}.',
                         'count': len(people)})


class TeamView(AdminAPIView):
    """POST /admin/team/ {email} makes an existing account staff (owner only)."""

    def post(self, request):
        if not request.user.is_superuser:
            return _error('Only the account owner can add admins.', status.HTTP_403_FORBIDDEN)
        email = str(request.data.get('email', '')).strip()
        user = User.objects.filter(email__iexact=email).first()
        if user is None:
            return _error('No account uses that email. They need to sign up in the app first.')
        if user.is_staff:
            return _error('That account is already an admin.')
        user.is_staff = True
        user.is_active = True
        user.save(update_fields=['is_staff', 'is_active'])
        return Response({'member': {'id': user.id, 'name': _name(user), 'email': user.email,
                                    'is_superuser': False, 'photo': None}},
                        status=status.HTTP_201_CREATED)


class TeamMemberView(AdminAPIView):
    def delete(self, request, pk):
        if not request.user.is_superuser:
            return _error('Only the account owner can remove admins.', status.HTTP_403_FORBIDDEN)
        user = User.objects.filter(pk=pk, is_staff=True).first()
        if user is None:
            return _error('Admin not found.', status.HTTP_404_NOT_FOUND)
        if user.is_superuser:
            return _error('The account owner can’t be removed.')
        user.is_staff = False
        user.save(update_fields=['is_staff'])
        _sign_out_everywhere(user)
        return Response({'message': f'{_name(user)} is no longer an admin.'})


# ------------------------------------------------------------------ account

MAX_PHOTO_BYTES = 5 * 1024 * 1024


def _me_json(request, user):
    return {
        'id': user.id,
        'name': user.name or '',
        'display_name': _name(user),
        'username': user.username or '',
        'email': user.email,
        'about': user.about or '',
        'photo': _photo(request, user.profile_photo),
        'is_superuser': user.is_superuser,
        'joined': user.date_joined.isoformat(),
        'last_login': user.last_login.isoformat() if user.last_login else None,
        'has_password': user.has_usable_password(),
    }


class MeView(AdminAPIView):
    """GET /admin/me/ → the signed-in admin's own profile.
    PATCH /admin/me/ (multipart or JSON): name, username, about, photo (file),
    remove_photo. The email is the sign-in identity and is read-only here;
    an `email` field is ignored."""

    def get(self, request):
        return Response({'me': _me_json(request, request.user)})

    def patch(self, request):
        from rest_framework import serializers as drf
        user = request.user
        data = request.data
        fields = []
        old_photo = user.profile_photo.name if user.profile_photo else ''
        photo_storage = user.profile_photo.storage if user.profile_photo else None

        if 'name' in data:
            name = str(data['name']).strip()
            if not name:
                return _error('Enter your name.')
            user.name = name[:150]
            fields.append('name')

        if 'username' in data:
            username = str(data['username']).strip()
            if username:
                if len(username) > 150 or not all(c.isalnum() or c in '._-' for c in username):
                    return _error('A username can only use letters, numbers, dots, dashes and underscores.')
                if User.objects.filter(username__iexact=username).exclude(pk=user.pk).exists():
                    return _error('That username is taken.')
            user.username = username or None
            fields.append('username')

        if 'about' in data:
            user.about = str(data['about']).strip()[:1000]
            fields.append('about')

        photo = data.get('photo')
        if photo is not None and hasattr(photo, 'read'):
            if photo.size > MAX_PHOTO_BYTES:
                return _error('The photo must be 5 MB or smaller.')
            from django.core.exceptions import ValidationError as DjangoValidationError
            try:
                drf.ImageField().to_internal_value(photo)
            except (drf.ValidationError, DjangoValidationError):
                return _error('That file isn’t an image.')
            user.profile_photo = photo
            fields.append('profile_photo')
        elif str(data.get('remove_photo', '')).lower() in ('true', '1'):
            user.profile_photo = None
            fields.append('profile_photo')

        if fields:
            with transaction.atomic():
                user.save(update_fields=fields)
                if 'profile_photo' in fields and old_photo and old_photo != (user.profile_photo.name if user.profile_photo else ''):
                    def remove_old():
                        try:
                            photo_storage.delete(old_photo)
                        except Exception as e:
                            logger.warning(f'Admin profile: could not remove {old_photo}: {e}')
                    transaction.on_commit(remove_old)
        return Response({'message': 'Profile saved.', 'me': _me_json(request, user)})


class MyPasswordView(AdminAPIView):
    """POST /admin/me/password/ {current_password, new_password}.
    Signs out every session (other browsers, the app) and returns a new
    token pair for this one; the dashboard's proxy puts it in the session
    cookie and never passes it to the browser."""
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = 'auth'

    def post(self, request):
        from django.contrib.auth.password_validation import validate_password
        from django.core.exceptions import ValidationError as DjangoValidationError
        from rest_framework_simplejwt.tokens import RefreshToken

        user = request.user
        current = str(request.data.get('current_password') or '')
        new = str(request.data.get('new_password') or '')
        if not new:
            return _error('Enter a new password.')
        if user.has_usable_password():
            if not user.check_password(current):
                return _error('Your current password is incorrect.')
            if current == new:
                return _error('The new password must be different from the current one.')
        try:
            validate_password(new, user)
        except DjangoValidationError as e:
            return _error(' '.join(e.messages))

        with transaction.atomic():
            user.set_password(new)
            user.save(update_fields=['password'])
            _sign_out_everywhere(user)
        refresh = RefreshToken.for_user(user)
        return Response({
            'message': 'Password changed. You were signed out everywhere else.',
            'access': str(refresh.access_token),
            'refresh': str(refresh),
        })
