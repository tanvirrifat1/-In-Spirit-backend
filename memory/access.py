"""Who may see or change a memorial (Person)."""
from django.db.models import Q
from django.http import Http404

from users.access import blocked_user_ids, friend_ids

from .models import Person


def visible_persons(user):
    """Memorials listed for `user`: their own, and friends' memorials shared
    with friends (or with anyone). Memorials of blocked users are hidden."""
    if user.is_staff:
        return Person.objects.all()
    return (
        Person.objects.filter(
            Q(user=user)
            | Q(managers__user=user)
            | Q(privacy__in=['friends', 'public'], user__in=friend_ids(user))
        )
        .exclude(user__in=blocked_user_ids(user))
        .distinct()
    )


def viewable_persons(user):
    """Memorials `user` may open: the listed ones plus any memorial shared
    with anyone who has its QR code. Memorials of blocked users are hidden."""
    if user.is_staff:
        return Person.objects.all()
    return (
        Person.objects.filter(
            Q(user=user)
            | Q(managers__user=user)
            | Q(privacy__in=['friends', 'public'], user__in=friend_ids(user))
            | Q(privacy='public')
        )
        .exclude(user__in=blocked_user_ids(user))
        .distinct()
    )


def get_visible_person(user, pk):
    """A memorial `user` may open (see viewable_persons)."""
    try:
        return viewable_persons(user).get(pk=pk)
    except Person.DoesNotExist:
        raise Http404('Person not found.')


def get_owned_person(user, pk):
    """The memorial if `user` owns it (staff may manage any)."""
    qs = Person.objects.all() if user.is_staff else Person.objects.filter(user=user)
    try:
        return qs.get(pk=pk)
    except Person.DoesNotExist:
        raise Http404('Person not found.')


def managed_persons(user):
    """Memorials `user` may edit and moderate: their own and the ones they
    were made a manager of (staff: all)."""
    if user.is_staff:
        return Person.objects.all()
    return Person.objects.filter(Q(user=user) | Q(managers__user=user)).distinct()


def get_managed_person(user, pk):
    try:
        return managed_persons(user).get(pk=pk)
    except Person.DoesNotExist:
        raise Http404('Person not found.')


def can_manage(user, person):
    """Owner, a manager of the memorial, or staff."""
    if not getattr(user, 'is_authenticated', False):
        return False
    if user.is_staff or person.user_id == user.id:
        return True
    return person.managers.filter(user=user).exists()
