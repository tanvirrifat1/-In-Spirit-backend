"""Free accounts can only view.

Any API request that changes something (POST, PUT, PATCH, DELETE) from a
logged-in user without a subscription is refused with 403 and
{"code": "subscription_required"}, except the few things everyone needs:
signing up and in, setting up the profile (name, photo), deleting the
account, sending feedback about the app, buying or cancelling a subscription, push-notification setup,
and memorial owners collecting the money they already received.

Staff are never limited. Chat messages are checked in chat/consumers.py.
"""
import re

from django.http import JsonResponse

from .access import has_full_access, subscription_required_body

SAFE_METHODS = ('GET', 'HEAD', 'OPTIONS')

ALWAYS_ALLOWED = [re.compile(p) for p in (
    # Account: sign up / in / out, profile name and photo, delete.
    r'^/api/users/(register|verify-otp|resend-otp|login|logout|google/login|apple/login|token/refresh)/$',
    r'^/api/users/password/',
    r'^/api/users/(update|profile|delete|feedback)/$',
    # Subscriptions.
    r'^/api/(create-subscription|checkout-session)/$',
    r'^/api/subscriptions/',
    r'^/api/webhooks/',
    # Push notifications and marking them read.
    r'^/api/notifications/(devices/|mark_all_read/$|\d+/mark_read/$)',
    # Memorial owners collecting money already given to them.
    r'^/api/tributes/(payout-account/|checkout/confirm/$|stripe/return/$)',
    r'^/api/persons/\d+/tributes/withdrawals/$',
    r'^/api/persons/\d+/verification/$',
    r'^/api/flower-orders/\d+/decide/$',
)]


def _user(request):
    from rest_framework_simplejwt.authentication import JWTAuthentication
    try:
        result = JWTAuthentication().authenticate(request)
    except Exception:
        return None  # Bad token: the view answers 401.
    return result[0] if result else None


class FreeUserReadOnlyMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        path = request.path
        if (
            request.method not in SAFE_METHODS
            and path.startswith('/api/')
            and not any(p.match(path) for p in ALWAYS_ALLOWED)
        ):
            user = _user(request)
            if user is not None and not has_full_access(user):
                return JsonResponse(subscription_required_body(), status=403)
        return self.get_response(request)
