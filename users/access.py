"""Shared relationship checks (friends / blocks) used by every app."""
from django.db.models import Q

from .models import BlockedUser, Friendlist


def blocked_user_ids(user):
    """Ids of users that `user` blocked or that blocked `user`."""
    if not user or not user.is_authenticated:
        return set()
    pairs = BlockedUser.objects.filter(
        Q(user=user) | Q(blocked_user=user)
    ).values_list('user_id', 'blocked_user_id')
    ids = set()
    for a, b in pairs:
        ids.add(b if a == user.id else a)
    return ids


def users_who_blocked(user):
    """Ids of users that blocked `user` (not the ones `user` blocked)."""
    return set(
        BlockedUser.objects.filter(blocked_user=user).values_list('user_id', flat=True)
    )


def is_blocked_between(a, b):
    """True when either user blocked the other."""
    if a is None or b is None:
        return False
    a_id = getattr(a, 'id', a)
    b_id = getattr(b, 'id', b)
    return BlockedUser.objects.filter(
        Q(user_id=a_id, blocked_user_id=b_id) | Q(user_id=b_id, blocked_user_id=a_id)
    ).exists()


def friend_ids(user):
    return set(Friendlist.objects.filter(user=user).values_list('friends_id', flat=True))


def are_friends(a, b):
    a_id = getattr(a, 'id', a)
    b_id = getattr(b, 'id', b)
    return Friendlist.objects.filter(user_id=a_id, friends_id=b_id).exists()
