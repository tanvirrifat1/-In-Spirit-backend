import logging

from django.contrib.contenttypes.models import ContentType
from django.db.models.signals import post_save
from django.dispatch import receiver

from notifications.models import Notification

from . import live  # also registers the notification badge signal
from .models import Message, ChatRoom

logger = logging.getLogger(__name__)


@receiver(post_save, sender=Message)
def notify_room_participants(sender, instance: Message, created, **kwargs):
    """One unread notification per sender and room, updated as new messages
    arrive (instead of one row per message), plus a push to the devices."""
    if not created:
        return

    room: ChatRoom = instance.room
    actor = instance.sender
    actor_name = actor.name or actor.username or 'Someone'
    preview = (instance.content or '').strip()
    if not preview:
        preview = 'Sent an attachment'
    target_ct = ContentType.objects.get_for_model(Message)

    # Muted members get no bell entry or push (their badge still updates).
    muted = live.muted_user_ids(room)
    for user in room.participants.exclude(pk=actor.pk).exclude(pk__in=muted):
        existing = Notification.objects.filter(
            recipient=user,
            actor=actor,
            notification_type='chat_message',
            is_read=False,
            extra_data__room_id=room.id,
        ).order_by('-created_at').first()

        if existing:
            count = int(existing.extra_data.get('count', 1)) + 1
            existing.extra_data = {**existing.extra_data, 'count': count, 'message_id': instance.id}
            existing.title = f'{count} new messages from {actor_name}'
            existing.message = preview[:200]
            existing.target_object_id = instance.id
            existing.save()
            notification = existing
        else:
            notification = Notification.objects.create(
                recipient=user,
                actor=actor,
                notification_type='chat_message',
                title=f'New message from {actor_name}',
                message=preview[:200],
                target_content_type=target_ct,
                target_object_id=instance.id,
                extra_data={'room_id': room.id, 'message_id': instance.id, 'count': 1},
            )

        try:
            from notifications.firebase_service import firebase_service
            firebase_service.send_to_user(
                user=user,
                title=f'{actor_name}',
                body=preview[:200],
                data={
                    'type': 'chat_message',
                    'room_id': str(room.id),
                    'notification_id': str(notification.id),
                },
                notification_id=notification.id,
            )
        except Exception as e:  # push failures must not break messaging
            logger.warning('Chat push failed: %s', e)

    live.tell_room_participants(instance)

