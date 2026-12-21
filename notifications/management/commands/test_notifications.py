from django.core.management.base import BaseCommand
from django.contrib.auth import get_user_model
from notifications.models import Notification, FCMDevice
from notifications.firebase_service import FirebaseService

User = get_user_model()


class Command(BaseCommand):
    help = 'Test the notification system'

    def add_arguments(self, parser):
        parser.add_argument('--user-id', type=int, help='User ID to test notifications for')

    def handle(self, *args, **options):
        user_id = options.get('user_id')
        
        if user_id:
            try:
                user = User.objects.get(id=user_id)
            except User.DoesNotExist:
                self.stdout.write(
                    self.style.ERROR(f'User with ID {user_id} does not exist')
                )
                return
        else:
            # Get the first user or create a test user
            user = User.objects.first()
            if not user:
                self.stdout.write(
                    self.style.ERROR('No users found in database')
                )
                return

        # Test creating a notification
        notification = Notification.objects.create(
            recipient=user,
            title='Test Notification',
            message='This is a test notification from the management command',
            notification_type='TEST',
            extra_data={'test': True}
        )

        self.stdout.write(
            self.style.SUCCESS(
                f'Created notification #{notification.id} for user {user.username} ({user.email})'
            )
        )

        # Test Firebase service initialization
        try:
            firebase_service = FirebaseService()
            self.stdout.write(
                self.style.SUCCESS('Firebase service initialized successfully')
            )
            
            # Note: This will only work if Firebase credentials are properly configured
            # For now, we'll just test the initialization
            
        except Exception as e:
            self.stdout.write(
                self.style.WARNING(f'Firebase service error: {str(e)}')
            )
            self.stdout.write(
                self.style.WARNING('This is expected if Firebase credentials are not configured')
            )

        # Display notification statistics
        total_notifications = Notification.objects.count()
        user_notifications = Notification.objects.filter(recipient=user).count()
        
        self.stdout.write(
            self.style.SUCCESS(
                f'\nNotification Statistics:'
                f'\n- Total notifications: {total_notifications}'
                f'\n- Notifications for {user.username}: {user_notifications}'
            )
        )

        # Display recent notifications
        recent_notifications = Notification.objects.filter(recipient=user).order_by('-created_at')[:5]
        
        if recent_notifications:
            self.stdout.write(self.style.SUCCESS('\nRecent notifications:'))
            for notif in recent_notifications:
                status = "Read" if notif.is_read else "Unread"
                self.stdout.write(f'  - [{status}] {notif.title}: {notif.message}')
