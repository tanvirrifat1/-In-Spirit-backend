"""
Notification functions for all apps in the project
"""
from .firebase_service import send_notification_to_user

# ========== POST APP NOTIFICATIONS ==========

def notify_post_liked(post, liked_by_user):
    """Notify when someone likes a post"""
    if post.user != liked_by_user:  # Don't notify self
        return send_notification_to_user(
            recipient=post.user,
            notification_type='post_like',
            title='New Like',
            message=f'{liked_by_user.name or liked_by_user.username} liked your post',
            actor=liked_by_user,
            target_object=post,
            extra_data={
                'post_id': post.id,
                'action': 'like'
            }
        )

def notify_post_commented(post, comment, commenter):
    """Notify when someone comments on a post"""
    if post.user != commenter:  # Don't notify self
        return send_notification_to_user(
            recipient=post.user,
            notification_type='post_comment',
            title='New Comment',
            message=f'{commenter.name or commenter.username} commented on your post: "{comment.text[:50]}..."',
            actor=commenter,
            target_object=comment,
            extra_data={
                'post_id': post.id,
                'comment_id': comment.id,
                'action': 'comment'
            }
        )

def notify_comment_liked(comment, liked_by_user):
    """Notify when someone likes a comment"""
    if comment.user != liked_by_user:  # Don't notify self
        return send_notification_to_user(
            recipient=comment.user,
            notification_type='comment_like',
            title='Comment Liked',
            message=f'{liked_by_user.name or liked_by_user.username} liked your comment',
            actor=liked_by_user,
            target_object=comment,
            extra_data={
                'comment_id': comment.id,
                'post_id': comment.post.id,
                'action': 'like_comment'
            }
        )

def notify_comment_replied(original_comment, reply_comment, replier):
    """Notify when someone replies to a comment"""
    if original_comment.user != replier:  # Don't notify self
        return send_notification_to_user(
            recipient=original_comment.user,
            notification_type='comment_reply',
            title='New Reply',
            message=f'{replier.name or replier.username} replied to your comment: "{reply_comment.text[:50]}..."',
            actor=replier,
            target_object=reply_comment,
            extra_data={
                'original_comment_id': original_comment.id,
                'reply_comment_id': reply_comment.id,
                'post_id': original_comment.post.id,
                'action': 'reply'
            }
        )

# ========== USERS APP NOTIFICATIONS ==========

def notify_friend_request_received(friend_request):
    """Notify when someone sends a friend request"""
    return send_notification_to_user(
        recipient=friend_request.receiver,
        notification_type='friend_request',
        title='New Friend Request',
        message=f'{friend_request.sender.name or friend_request.sender.username} sent you a friend request',
        actor=friend_request.sender,
        target_object=friend_request,
        extra_data={
            'friend_request_id': friend_request.id,
            'sender_id': friend_request.sender.id,
            'action': 'friend_request'
        }
    )

def notify_friend_request_accepted(friend_request):
    """Notify when someone accepts your friend request"""
    return send_notification_to_user(
        recipient=friend_request.sender,
        notification_type='friend_accepted',
        title='Friend Request Accepted',
        message=f'{friend_request.receiver.name or friend_request.receiver.username} accepted your friend request',
        actor=friend_request.receiver,
        target_object=friend_request,
        extra_data={
            'friend_request_id': friend_request.id,
            'accepted_by_id': friend_request.receiver.id,
            'action': 'friend_accepted'
        }
    )

# ========== MEMORY APP NOTIFICATIONS ==========

def notify_memory_shared(memory, shared_by_user, shared_with_user):
    """Notify when someone shares a memory with you"""
    if shared_with_user != shared_by_user:  # Don't notify self
        return send_notification_to_user(
            recipient=shared_with_user,
            notification_type='memory_share',
            title='Memory Shared',
            message=f'{shared_by_user.name or shared_by_user.username} shared a memory with you: "{memory.title[:50]}..."',
            actor=shared_by_user,
            target_object=memory,
            extra_data={
                'memory_id': memory.id,
                'shared_by_id': shared_by_user.id,
                'action': 'memory_share'
            }
        )

def notify_memory_commented(memory, comment, commenter):
    """Notify when someone comments on a memory"""
    if memory.user != commenter:  # Don't notify self
        return send_notification_to_user(
            recipient=memory.user,
            notification_type='post_comment',  # Reuse post_comment type
            title='Memory Comment',
            message=f'{commenter.name or commenter.username} commented on your memory: "{comment.text[:50]}..."',
            actor=commenter,
            target_object=comment,
            extra_data={
                'memory_id': memory.id,
                'comment_id': comment.id,
                'action': 'memory_comment'
            }
        )

# ========== SUBSCRIPTION APP NOTIFICATIONS ==========

def notify_subscription_updated(user, subscription_type, is_upgrade=True):
    """Notify when subscription is updated"""
    action = "upgraded" if is_upgrade else "updated"
    return send_notification_to_user(
        recipient=user,
        notification_type='subscription_update',
        title='Subscription Updated',
        message=f'Your subscription has been {action} to {subscription_type.title()}',
        actor=None,  # System notification
        target_object=None,
        extra_data={
            'subscription_type': subscription_type,
            'action': 'subscription_update',
            'is_upgrade': is_upgrade
        }
    )

def notify_subscription_expired(user, subscription_type):
    """Notify when subscription expires"""
    return send_notification_to_user(
        recipient=user,
        notification_type='subscription_update',
        title='Subscription Expired',
        message=f'Your {subscription_type.title()} subscription has expired',
        actor=None,  # System notification
        target_object=None,
        extra_data={
            'subscription_type': subscription_type,
            'action': 'subscription_expired'
        }
    )

def notify_payment_failed(user, subscription_type):
    """Notify when payment fails"""
    return send_notification_to_user(
        recipient=user,
        notification_type='subscription_update',
        title='Payment Failed',
        message=f'Payment failed for your {subscription_type.title()} subscription. Please update your payment method.',
        actor=None,  # System notification
        target_object=None,
        extra_data={
            'subscription_type': subscription_type,
            'action': 'payment_failed'
        }
    )

# ========== CONDOLENCE APP NOTIFICATIONS ==========

def notify_condolence_received(condolence, sender):
    """Notify the memorial's owner when someone sends a condolence"""
    recipient = condolence.person.user
    if recipient is not None and recipient != sender:  # Don't notify self
        return send_notification_to_user(
            recipient=recipient,
            notification_type='system',  # Use system for condolence
            title='Condolence Received',
            message=f'{sender.name or sender.username} sent you a condolence message',
            actor=sender,
            target_object=condolence,
            extra_data={
                'condolence_id': condolence.id,
                'sender_id': sender.id,
                'action': 'condolence_received'
            }
        )

# ========== EVENT APP NOTIFICATIONS ==========

def notify_event_invitation(event, invited_user, invited_by_user):
    """Notify when someone invites you to an event"""
    if invited_user != invited_by_user:  # Don't notify self
        return send_notification_to_user(
            recipient=invited_user,
            notification_type='system',  # Use system for event
            title='Event Invitation',
            message=f'{invited_by_user.name or invited_by_user.username} invited you to "{event.title}"',
            actor=invited_by_user,
            target_object=event,
            extra_data={
                'event_id': event.id,
                'invited_by_id': invited_by_user.id,
                'action': 'event_invitation'
            }
        )

def notify_event_reminder(event, user):
    """Notify user about upcoming event"""
    return send_notification_to_user(
        recipient=user,
        notification_type='system',
        title='Event Reminder',
        message=f'Reminder: "{event.title}" is starting soon',
        actor=None,  # System notification
        target_object=event,
        extra_data={
            'event_id': event.id,
            'action': 'event_reminder'
        }
    )

# ========== SYSTEM NOTIFICATIONS ==========

def notify_system_message(user, title, message, extra_data=None):
    """Send a system notification to user"""
    return send_notification_to_user(
        recipient=user,
        notification_type='system',
        title=title,
        message=message,
        actor=None,  # System notification
        target_object=None,
        extra_data=extra_data or {}
    )

def notify_welcome_user(user):
    """Send welcome notification to new user"""
    return send_notification_to_user(
        recipient=user,
        notification_type='system',
        title='Welcome to Inspirit!',
        message='Thank you for joining Inspirit. Start by creating your first post or adding friends!',
        actor=None,
        target_object=None,
        extra_data={'action': 'welcome'}
    )

# ========== BULK NOTIFICATIONS ==========

def notify_multiple_users(users, notification_type, title, message, actor=None, target_object=None, extra_data=None):
    """Send notification to multiple users"""
    notifications = []
    for user in users:
        notification = send_notification_to_user(
            recipient=user,
            notification_type=notification_type,
            title=title,
            message=message,
            actor=actor,
            target_object=target_object,
            extra_data=extra_data
        )
        notifications.append(notification)
    return notifications

def notify_all_friends(user, notification_type, title, message, target_object=None, extra_data=None):
    """Send notification to all friends of a user"""
    from users.models import Friendlist
    
    friends = Friendlist.objects.filter(user=user).values_list('friends', flat=True)
    if friends:
        from users.models import User
        friend_users = User.objects.filter(id__in=friends)
        return notify_multiple_users(
            users=friend_users,
            notification_type=notification_type,
            title=title,
            message=message,
            actor=user,
            target_object=target_object,
            extra_data=extra_data
        )
    return []
