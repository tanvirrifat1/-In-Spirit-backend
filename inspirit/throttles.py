"""Per-user limit on requests that change something (posting condolences,
comments, likes, reports...), so one account can't flood memorials or push
notifications. Reads are not limited. Rate: WRITE_THROTTLE_RATE (env)."""
from rest_framework.throttling import UserRateThrottle

SAFE_METHODS = ('GET', 'HEAD', 'OPTIONS')


class WriteRateThrottle(UserRateThrottle):
    scope = 'write'

    def allow_request(self, request, view):
        if request.method in SAFE_METHODS:
            return True
        if getattr(request.user, 'is_staff', False):
            return True  # admin-dashboard bulk actions
        return super().allow_request(request, view)
