"""Who currently has a subscription, and what it allows.

Free users (no subscription) may only view; see middleware.py for the few
actions they keep. A subscription gives access while Stripe says it is
trialing, active or past_due (a short grace period while Stripe retries a
failed renewal). A cancelled subscription stays active until its period
ends, then Stripe ends it.

Upload limits count the photos and videos a user has right now on posts,
memories and events, like a storage quota: deleting one frees a slot, and
nothing is deleted when a plan ends or changes.
"""
import os
from datetime import timedelta

from django.utils import timezone
from rest_framework.exceptions import PermissionDenied

from .models import Subscription

# Subscription states that count as subscribed (past_due = grace period).
ACCESS_STATUSES = ('active', 'trialing', 'past_due')

# User.subscription_status values, matched against the plan name.
TIERS = ('gold', 'premium', 'basic')

# A subscription whose period ended this long ago without news from
# Stripe is re-checked with Stripe (at most every RECHECK_EVERY).
STALE_AFTER = timedelta(hours=1)
RECHECK_EVERY = timedelta(minutes=10)

VIDEO_EXTENSIONS = {'.mp4', '.mov', '.m4v', '.avi', '.mkv', '.webm', '.3gp', '.3g2', '.mpeg', '.mpg'}


def _fresh(sub):
    """`sub` after re-checking it with Stripe if its period ended long ago
    (a missed renewal or end webhook). None when it no longer gives access.
    If Stripe can't be reached the user keeps access and it is checked
    again later."""
    end = sub.current_period_end
    now = timezone.now()
    if end is None or end + STALE_AFTER > now or sub.updated_at + RECHECK_EVERY > now:
        return sub
    from . import stripe_sync
    stripe_sync.refresh(sub)
    sub.refresh_from_db()
    return sub if sub.status in ACCESS_STATUSES else None


def current_subscription(user):
    """The newest subscription that still gives access, or None."""
    if not getattr(user, 'is_authenticated', False):
        return None
    sub = (
        Subscription.objects.filter(user=user, status__in=ACCESS_STATUSES)
        .select_related('plan')
        .order_by('-created_at')
        .first()
    )
    return _fresh(sub) if sub else None


def is_subscribed(user):
    return current_subscription(user) is not None


def has_full_access(user):
    """Subscribers, and staff (admins aren't limited)."""
    return bool(getattr(user, 'is_staff', False)) or is_subscribed(user)


def trial_available(user):
    """Each account gets one free trial."""
    if not getattr(user, 'is_authenticated', False):
        return True
    return not Subscription.objects.filter(user=user, trial_start__isnull=False).exists()


def tier_for_plan(plan):
    name = (plan.name or '').lower()
    return next((tier for tier in TIERS if tier in name), None)


def sync_user_access(user):
    """subscription_status follows the plan of the user's current subscription."""
    sub = current_subscription(user)
    tier = tier_for_plan(sub.plan) if sub else None
    if user.subscription_status != tier:
        user.subscription_status = tier
        user.save(update_fields=['subscription_status'])


# ------------------------------------------------------------- uploads

def is_video(name):
    return os.path.splitext(str(name or ''))[1].lower() in VIDEO_EXTENSIONS


def usage(user):
    """Photos and videos the user has now on posts, memories and events."""
    from event.models import EventImage
    from memory.models import MemoryImage
    from post.models import PostMedia

    post_files = PostMedia.objects.filter(post__user=user).values_list('file', flat=True)
    videos = sum(1 for f in post_files if is_video(f))
    photos = (
        len(post_files) - videos
        + MemoryImage.objects.filter(memory__user=user).count()
        + EventImage.objects.filter(event__user=user).count()
    )
    return {'photos': photos, 'videos': videos}


def check_upload(user, files, replacing=()):
    """Raises 403 (code upload_limit) when uploading `files` would take
    the user over their plan's limits. `replacing` = stored file names the
    upload replaces (they no longer count)."""
    if not files or getattr(user, 'is_staff', False):
        return
    sub = current_subscription(user)
    if sub is None:
        raise PermissionDenied(subscription_required_body())
    plan = sub.plan
    new_videos = sum(1 for f in files if is_video(getattr(f, 'name', f)))
    new_photos = len(files) - new_videos
    old_videos = sum(1 for f in replacing if is_video(f))
    old_photos = len(replacing) - old_videos
    used = usage(user)
    for kind, limit, now, added in (
        ('photos', plan.photo_limit, used['photos'] - old_photos, new_photos),
        ('videos', plan.video_limit, used['videos'] - old_videos, new_videos),
    ):
        if limit is not None and added and now + added > limit:
            left = max(limit - now, 0)
            raise PermissionDenied({
                'error': (
                    f'Your {plan.name} plan allows {limit} {kind}. You have {left} left. '
                    f'Delete some {kind} or upgrade your plan.'
                ),
                'code': 'upload_limit',
            })


def subscription_required_body():
    return {
        'error': 'Subscribe to do this. Free accounts can only view.',
        'code': 'subscription_required',
    }
