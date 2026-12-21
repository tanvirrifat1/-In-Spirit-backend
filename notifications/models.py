from django.conf import settings
from django.db import models
from django.contrib.contenttypes.models import ContentType
from django.contrib.contenttypes.fields import GenericForeignKey

class Notification(models.Model):
    NOTIFICATION_TYPES = [
        ('friend_request', 'Friend Request'),
        ('friend_accepted', 'Friend Request Accepted'),
        ('post_like', 'Post Liked'),
        ('post_comment', 'Post Comment'),
        ('comment_like', 'Comment Liked'),
        ('comment_reply', 'Comment Reply'),
        ('post_mention', 'Post Mention'),
        ('memory_share', 'Memory Shared'),
        ('subscription_update', 'Subscription Update'),
        ('chat_message', 'Chat Message'),
        ('system', 'System Notification'),
    ]
    
    # Who should receive this notification
    recipient = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        related_name='notifications',
        on_delete=models.CASCADE
    )
    # Who triggered it (e.g. the sender of a message, author of a post, etc.)
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        related_name='actor_notifications',
        on_delete=models.CASCADE,
        null=True, blank=True
    )
    # Notification type
    notification_type = models.CharField(max_length=50, choices=NOTIFICATION_TYPES)
    
    # Title and message for the notification
    title = models.CharField(max_length=255)
    message = models.TextField()
    
    # Generic link to any object (Post, Comment, FriendRequest, etc.)
    target_content_type = models.ForeignKey(
        ContentType,
        on_delete=models.CASCADE,
        null=True, blank=True
    )
    target_object_id = models.PositiveIntegerField(null=True, blank=True)
    target = GenericForeignKey('target_content_type', 'target_object_id')

    # Status fields
    is_read = models.BooleanField(default=False)
    is_sent = models.BooleanField(default=False)  # Track if FCM was sent
    sent_at = models.DateTimeField(null=True, blank=True)
    
    # Additional data for Firebase (JSON field for extra payload)
    extra_data = models.JSONField(default=dict, blank=True)

    # Timestamps
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-created_at']
        indexes = [
            models.Index(fields=['recipient', 'is_read']),
            models.Index(fields=['created_at']),
            models.Index(fields=['notification_type']),
        ]

    def __str__(self):
        return f"{self.title} - {self.recipient.username}"

class FCMDevice(models.Model):
    """Store FCM registration tokens for users"""
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        related_name='fcm_devices',
        on_delete=models.CASCADE
    )
    # FCM registration token
    registration_token = models.TextField(unique=True)
    
    # Device info
    device_type = models.CharField(max_length=20, choices=[
        ('android', 'Android'),
        ('ios', 'iOS'),
        ('web', 'Web'),
    ], default='android')
    device_name = models.CharField(max_length=255, blank=True)
    
    # Status
    is_active = models.BooleanField(default=True)
    
    # Timestamps
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    last_used = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-last_used']
        unique_together = ['user', 'registration_token']

    def __str__(self):
        return f"{self.user.username} - {self.device_type}"
