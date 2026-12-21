"""Live updates for the app over each user's inbox socket (users/inbox/):
unread chat counts, online status and the notification badge.

Events sent to the app (JSON, field "type"):
  room_updated  a room got a message: room_id, message, sender, timestamp,
                unread_count (for the receiving user)
  room_read     the user read a room (on any device): room_id
  room_changed  a room was created, edited or deleted, or its members
                changed: room_id (reload the list)
  presence      a chat contact went online/offline: user_id, is_online,
                last_seen
  notification  the user's unread notification count changed:
                unread_count
"""
import logging
from datetime import timedelta

from asgiref.sync import async_to_sync
from channels.layers import get_channel_layer
from django.contrib.auth import get_user_model
from django.db.models import F
from django.db.models.signals import post_save
from django.dispatch import receiver
from django.utils import timezone

from notifications.models import Notification

from .models import ChatRoom, RoomReadState, RoomUserSettings

logger = logging.getLogger(__name__)

# A user is online while they have an open inbox socket that has pinged
# recently (the app pings every 25 s); the time limit covers sockets that
# died without closing, e.g. a server restart.
ONLINE_WINDOW = timedelta(seconds=90)


def inbox_group(user_id):
    """Channel group of one user's inbox socket."""
    return f"inbox_{user_id}"


def push_to_user(user_id, payload):
    """Sends [payload] to all of the user's open inbox sockets. Never raises:
    live updates must not break the request that caused them."""
    try:
        layer = get_channel_layer()
        if layer is None:
            return
        async_to_sync(layer.group_send)(
            inbox_group(user_id), {'type': 'inbox.event', 'payload': payload}
        )
    except Exception as e:
        logger.warning('Live update to user %s failed: %s', user_id, e)


# ------------------------------------------------- per-user room settings

def room_settings(room, user):
    """[user]'s mute/clear settings for [room] (None if never set)."""
    return RoomUserSettings.objects.filter(room=room, user=user).first()


def visible_messages(room, user):
    """[room]'s messages that [user] has not cleared."""
    settings_ = room_settings(room, user)
    messages = room.messages.all()
    if settings_ and settings_.cleared_at:
        messages = messages.filter(timestamp__gt=settings_.cleared_at)
    return messages


def is_muted(room, user):
    settings_ = room_settings(room, user)
    return bool(settings_ and settings_.is_muted)


def muted_user_ids(room):
    return set(
        RoomUserSettings.objects.filter(room=room, is_muted=True)
        .values_list('user_id', flat=True)
    )


# ------------------------------------------------------------------ unread

def unread_count(room, user):
    """Messages from others in [room] that [user] has not read yet (and
    has not cleared)."""
    state = RoomReadState.objects.filter(room=room, user=user).first()
    messages = visible_messages(room, user).exclude(sender=user)
    if state:
        messages = messages.filter(timestamp__gt=state.last_read_at)
    return messages.count()


def mark_room_read(room, user):
    """Records that [user] has read everything in [room]: their unread count
    becomes 0, the others' messages show as read, and the room's chat
    notifications are marked read."""
    now = timezone.now()
    RoomReadState.objects.update_or_create(
        room=room, user=user, defaults={'last_read_at': now}
    )
    room.messages.exclude(sender=user).filter(is_read=False).update(is_read=True)
    changed = Notification.objects.filter(
        recipient=user,
        notification_type='chat_message',
        is_read=False,
        extra_data__room_id=room.id,
    ).update(is_read=True)
    push_to_user(user.pk, {'type': 'room_read', 'room_id': room.id})
    if changed:
        push_notification_count(user.pk)


def tell_room_participants(message):
    """A room got [message]: every participant's chat list moves it to the
    top with the new preview and their own unread count."""
    room = message.room
    for user in room.participants.all():
        push_to_user(user.pk, {
            'type': 'room_updated',
            'room_id': room.id,
            'message': message.content or '',
            'sender': message.sender.username,
            'timestamp': message.timestamp.isoformat(),
            'unread_count': 0 if user.pk == message.sender_id else unread_count(room, user),
        })


def tell_room_changed(user_ids, room_id):
    """A room was created, edited, deleted, or gained/lost members: these
    users' chat lists reload it (room_changed carries no details)."""
    for user_id in set(user_ids):
        push_to_user(user_id, {'type': 'room_changed', 'room_id': room_id})


def member_ids(room):
    return list(room.participants.values_list('pk', flat=True))


# ---------------------------------------------------------------- presence

def is_online(user):
    return bool(
        user.online_sockets > 0
        and user.last_seen
        and user.last_seen >= timezone.now() - ONLINE_WINDOW
    )


def presence_of(user):
    return {
        'is_online': is_online(user),
        'last_seen': user.last_seen.isoformat() if user.last_seen else None,
    }


def _contact_ids(user_id):
    """Users who share a chat room with [user_id] (they see their status)."""
    rooms = ChatRoom.objects.filter(participants=user_id).values('id')
    return set(
        get_user_model().objects.filter(chatrooms__in=rooms)
        .exclude(pk=user_id)
        .values_list('pk', flat=True)
        .distinct()
    )


def _tell_contacts(user):
    payload = {'type': 'presence', 'user_id': user.pk, **presence_of(user)}
    for contact_id in _contact_ids(user.pk):
        push_to_user(contact_id, payload)


def socket_opened(user_id):
    User = get_user_model()
    User.objects.filter(pk=user_id).update(
        online_sockets=F('online_sockets') + 1, last_seen=timezone.now()
    )
    user = User.objects.filter(pk=user_id).first()
    if user is None:
        return
    if user.online_sockets == 1:  # just came online
        _tell_contacts(user)


def socket_pinged(user_id):
    get_user_model().objects.filter(pk=user_id).update(last_seen=timezone.now())


def socket_closed(user_id):
    User = get_user_model()
    User.objects.filter(pk=user_id, online_sockets__gt=0).update(
        online_sockets=F('online_sockets') - 1
    )
    User.objects.filter(pk=user_id).update(last_seen=timezone.now())
    user = User.objects.filter(pk=user_id).first()
    if user is None:  # the account was deleted while connected
        return
    if user.online_sockets == 0:  # just went offline
        _tell_contacts(user)


# ----------------------------------------------------------- notifications

def unread_notification_count(user_id):
    return Notification.objects.filter(recipient_id=user_id, is_read=False).count()


def push_notification_count(user_id):
    push_to_user(user_id, {
        'type': 'notification',
        'unread_count': unread_notification_count(user_id),
    })


@receiver(post_save, sender=Notification)
def notification_saved(sender, instance, **kwargs):
    """New or updated notification (e.g. "3 new messages from …"): the
    recipient's bell badge updates live."""
    push_notification_count(instance.recipient_id)
