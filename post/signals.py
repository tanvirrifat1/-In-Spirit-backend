from django.db.models.signals import post_save, post_delete
from django.dispatch import receiver
from django.db.models import F

from .models import PostReaction, CommentReaction, Post, Comment

@receiver(post_save, sender=PostReaction)
def on_post_like(sender, instance, created, **kwargs):
    if created:
        # increment count
        Post.objects.filter(pk=instance.post_id).update(react_count=F('react_count') + 1)
        # Send notification
        try:
            from notifications.notification_utils import notify_post_liked
            notify_post_liked(instance.post, instance.user)
        except ImportError:
            pass  # Notifications app not available

@receiver(post_delete, sender=PostReaction)
def on_post_unlike(sender, instance, **kwargs):
    Post.objects.filter(pk=instance.post_id, react_count__gt=0).update(react_count=F('react_count') - 1)

@receiver(post_save, sender=CommentReaction)
def on_comment_like(sender, instance, created, **kwargs):
    if created:
        Comment.objects.filter(pk=instance.comment_id).update(react_count=F('react_count') + 1)
        # Send notification
        try:
            from notifications.notification_utils import notify_comment_liked
            notify_comment_liked(instance.comment, instance.user)
        except ImportError:
            pass  # Notifications app not available

@receiver(post_delete, sender=CommentReaction)
def on_comment_unlike(sender, instance, **kwargs):
    Comment.objects.filter(pk=instance.comment_id, react_count__gt=0).update(react_count=F('react_count') - 1)

@receiver(post_save, sender=Comment)
def on_post_comment(sender, instance, created, **kwargs):
    if not created:
        return
    
    # Send notification to post owner
    try:
        from notifications.notification_utils import notify_post_commented
        notify_post_commented(instance.post, instance, instance.user)
    except ImportError:
        pass  # Notifications app not available
