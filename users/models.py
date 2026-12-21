from django.db import models
from django.contrib.auth.models import AbstractUser
import secrets

# Create your models here.

class User(AbstractUser):
    
    email = models.EmailField(unique=True)
    username = models.CharField(max_length=150, unique=True, null=True, blank=True)
    name = models.CharField(max_length=150, null=True, blank=True)
    profile_photo= models.ImageField(upload_to='user_images/profile_photo', null=True, blank=True)
    about = models.TextField(null=True, blank=True)
    subscription_status = models.CharField(
        choices=[
            ('basic', 'Basic'),
            ('premium', 'Premium'),
            ('gold', 'Gold')
        ],
        null=True,
        blank=True
    )
    is_verified = models.BooleanField(default=False)
    is_active = models.BooleanField(default=False)
    facebook_id = models.CharField(max_length=255, null=True, blank=True)
    instagram_id = models.CharField(max_length=255, null=True, blank=True)
    twitter_id = models.CharField(max_length=255, null=True, blank=True)
    thread_id = models.CharField(max_length=255, null=True, blank=True)
    # The `sub` claim of the user's Google / Apple ID token (see social_auth.py).
    google_sub = models.CharField(max_length=255, unique=True, null=True, blank=True)
    apple_sub = models.CharField(max_length=255, unique=True, null=True, blank=True)
    stripe_customer_id = models.CharField(max_length=255, null=True, blank=True)
    pass_reset = models.BooleanField(default=False)
    # Password reset is only allowed shortly after the reset OTP was confirmed.
    pass_reset_expires_at = models.DateTimeField(null=True, blank=True)
    # Presence: open live sockets (the app's inbox socket) and when the user
    # was last connected. See chat/live.py.
    online_sockets = models.PositiveIntegerField(default=0)
    last_seen = models.DateTimeField(null=True, blank=True)

    USERNAME_FIELD = 'email'
    REQUIRED_FIELDS = ['name', 'username']


    def __str__(self):
        return self.username or self.email or f'User {self.id}'

class OTP(models.Model):
    email = models.EmailField(unique=True)
    password = models.CharField(max_length=128)  # hashed password
    otp_code = models.CharField(max_length=6)
    created_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField()
    # Wrong guesses; the code is invalidated after MAX_ATTEMPTS.
    attempts = models.PositiveSmallIntegerField(default=0)

    MAX_ATTEMPTS = 5
    LIFETIME_MINUTES = 10

    def generate_otp(self):
        # secrets, not random: the code must not be predictable.
        self.otp_code = f'{secrets.randbelow(1_000_000):06d}'
        from datetime import timedelta
        from django.utils import timezone
        now = timezone.now()
        if not self.created_at:
            self.created_at = now
        self.expires_at = now + timedelta(minutes=self.LIFETIME_MINUTES)
        self.attempts = 0
        self.save()
        return self.otp_code

    def is_valid(self):
        from django.utils import timezone
        return timezone.now() <= self.expires_at and self.attempts < self.MAX_ATTEMPTS

    def register_failed_attempt(self):
        """Counts a wrong guess and deletes the code once attempts run out."""
        self.attempts += 1
        if self.attempts >= self.MAX_ATTEMPTS:
            self.delete()
        else:
            self.save(update_fields=['attempts'])

class Friendlist(models.Model):
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='User_in_Friendlist')
    friends = models.ForeignKey(User, on_delete=models.CASCADE, related_name='User_s_friends')
    created_at = models.DateTimeField(auto_now_add=True)
    is_following = models.BooleanField(default=False)

    def __str__(self):
        return f"{self.user} - {self.friends}"

class FriendRequest(models.Model):
    sender = models.ForeignKey(User, on_delete=models.CASCADE, related_name='sent_friend_requests')
    receiver = models.ForeignKey(User, on_delete=models.CASCADE, related_name='received_friend_requests')
    status = models.CharField(max_length=20, choices=[('pending', 'Pending'), ('accepted', 'Accepted'), ('rejected', 'Rejected')])
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.sender} - {self.receiver}"

class BlockedUser(models.Model):
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='blocked_users')
    blocked_user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='blocked_by_users')
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.user} - {self.blocked_user}"


class UserReport(models.Model):
    """A user reporting another user (from a chat), for admins to review."""
    REASONS = [
        ('inappropriate', 'Inappropriate Content'),
        ('misinformation', 'Misinformation'),
        ('spam', 'Spam'),
        ('harassment', 'Harassment or Hate Speech'),
        ('privacy', 'Privacy Violation'),
        ('other', 'Other'),
    ]
    reporter = models.ForeignKey(User, on_delete=models.CASCADE, related_name='user_reports_made')
    reported_user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='user_reports_received')
    reason = models.CharField(max_length=30, choices=REASONS)
    details = models.TextField(blank=True)
    # The chat it was reported from, if any (kept if the chat is deleted).
    room = models.ForeignKey('chat.ChatRoom', on_delete=models.SET_NULL, null=True, blank=True, related_name='user_reports')
    is_reviewed = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ('reporter', 'reported_user')  # one report per pair
        ordering = ['-created_at']

    def __str__(self):
        return f"{self.reporter} reported {self.reported_user} ({self.reason})"


class Feedback(models.Model):
    """Feedback about the app sent from Settings > Feedback, for admins to read."""
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='feedback')
    message = models.TextField(max_length=2000)
    is_reviewed = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']
        verbose_name_plural = 'feedback'

    def __str__(self):
        return f"{self.user}: {self.message[:40]}"
