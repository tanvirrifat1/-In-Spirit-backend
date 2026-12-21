"""Post visibility helpers."""
from django.db.models import Q
from django.utils import timezone


def published_q():
    """Posts that are not scheduled, or whose scheduled time has passed.

    Scheduled date/time are interpreted in the server time zone (UTC).
    """
    now = timezone.localtime()
    return (
        Q(scheduled_date__isnull=True)
        | Q(scheduled_date__lt=now.date())
        | Q(scheduled_date=now.date(), scheduled_time__lte=now.time())
    )
