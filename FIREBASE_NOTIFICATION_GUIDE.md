# Firebase Notification System - Implementation Guide

## Overview
This document describes the complete Firebase Cloud Messaging (FCM) notification system implementation for the Inspirit social platform.

## Architecture

### Core Components

1. **Models** (`notifications/models.py`)
   - `Notification`: Stores all notifications with metadata
   - `FCMDevice`: Manages user device tokens for push notifications

2. **Firebase Service** (`notifications/firebase_service.py`)
   - Singleton service for Firebase Admin SDK integration
   - Handles FCM token sending and multicast messaging
   - Supports JSON credential configuration

3. **Notification Utilities** (`notifications/notification_utils.py`)
   - Comprehensive notification functions for all app interactions
   - Handles post likes, comments, friend requests, memories, subscriptions
   - Automatic Firebase push notification sending

4. **API Views** (`notifications/views.py`)
   - REST API endpoints for notification management
   - FCM device registration and management
   - Notification CRUD operations with pagination

## Configuration

### Django Settings
Add to `settings.py`:
```python
# Firebase Configuration
FIREBASE_CREDENTIALS = os.getenv('FIREBASE_CREDENTIALS')  # JSON string
# Alternative: FIREBASE_CREDENTIALS_PATH = os.getenv('FIREBASE_CREDENTIALS_PATH')
```

### Environment Variables
Set in your `.env` file:
```bash
# Option 1: JSON string (recommended for deployment)
FIREBASE_CREDENTIALS='{"type": "service_account", "project_id": "your-project", ...}'

# Option 2: File path (for development)
FIREBASE_CREDENTIALS_PATH="/path/to/service-account-key.json"
```

## API Endpoints

### Notifications
- `GET /api/notifications/` - List user notifications (paginated)
- `POST /api/notifications/` - Create notification
- `GET /api/notifications/{id}/` - Get notification details
- `PATCH /api/notifications/{id}/` - Update notification (mark as read)
- `DELETE /api/notifications/{id}/` - Delete notification
- `POST /api/notifications/{id}/mark-read/` - Mark notification as read
- `POST /api/notifications/mark-all-read/` - Mark all user notifications as read

### FCM Device Management
- `GET /api/notifications/devices/` - List user devices
- `POST /api/notifications/devices/` - Register new device
- `DELETE /api/notifications/devices/{id}/` - Remove device
- `POST /api/notifications/devices/refresh-token/` - Update device token

## Notification Types

### Supported Types
- `POST_LIKED` - When someone likes a post
- `POST_COMMENTED` - When someone comments on a post
- `FRIEND_REQUEST_RECEIVED` - New friend request
- `FRIEND_REQUEST_ACCEPTED` - Friend request accepted
- `FRIEND_REQUEST_REJECTED` - Friend request rejected
- `MEMORY_SHARED` - New memory shared
- `MEMORY_LIKED` - Memory received a like
- `MEMORY_COMMENTED` - Memory received a comment
- `SUBSCRIPTION_ACTIVATED` - Subscription activated
- `SUBSCRIPTION_CANCELLED` - Subscription cancelled
- `SUBSCRIPTION_PAYMENT_FAILED` - Payment failed
- `CHAT_MESSAGE` - New chat message
- `TEST` - Test notifications

## Usage Examples

### Creating Notifications
```python
from notifications.notification_utils import (
    notify_post_liked,
    notify_friend_request_received,
    notify_subscription_activated
)

# Notify when post is liked
notify_post_liked(post_instance, liker_user)

# Notify friend request
notify_friend_request_received(sender_user, recipient_user)

# Notify subscription activation
notify_subscription_activated(user_instance, subscription_data)
```

### Client-Side Integration
```javascript
// Register FCM device
const response = await fetch('/api/notifications/devices/', {
    method: 'POST',
    headers: {
        'Authorization': 'Bearer ' + token,
        'Content-Type': 'application/json'
    },
    body: JSON.stringify({
        device_token: fcmToken,
        device_type: 'web'  // or 'android', 'ios'
    })
});

// Get notifications
const notifications = await fetch('/api/notifications/', {
    headers: {
        'Authorization': 'Bearer ' + token
    }
});

// Mark notification as read
await fetch(`/api/notifications/${notificationId}/mark-read/`, {
    method: 'POST',
    headers: {
        'Authorization': 'Bearer ' + token
    }
});
```

## Database Schema

### Notification Model
```sql
CREATE TABLE notifications_notification (
    id SERIAL PRIMARY KEY,
    recipient_id INTEGER REFERENCES users_user(id),
    actor_id INTEGER REFERENCES users_user(id),
    title VARCHAR(255) NOT NULL,
    message TEXT NOT NULL,
    notification_type VARCHAR(50) NOT NULL,
    is_read BOOLEAN DEFAULT FALSE,
    is_sent BOOLEAN DEFAULT FALSE,
    extra_data JSONB,
    created_at TIMESTAMP DEFAULT NOW(),
    updated_at TIMESTAMP DEFAULT NOW(),
    sent_at TIMESTAMP NULL
);
```

### FCMDevice Model
```sql
CREATE TABLE notifications_fcmdevice (
    id SERIAL PRIMARY KEY,
    user_id INTEGER REFERENCES users_user(id),
    device_token VARCHAR(255) UNIQUE NOT NULL,
    device_type VARCHAR(20) NOT NULL,
    is_active BOOLEAN DEFAULT TRUE,
    created_at TIMESTAMP DEFAULT NOW(),
    updated_at TIMESTAMP DEFAULT NOW()
);
```

## Testing

### Management Command
Test the notification system:
```bash
python manage.py test_notifications --user-id 1
```

### Manual Testing
1. Create a notification via API
2. Register an FCM device
3. Trigger notification functions
4. Verify push notifications are sent

## Integration Points

### Signal Handlers
The system integrates with Django signals to automatically send notifications:
- `post/signals.py` - Post interactions
- `users/signals.py` - Friend requests (can be added)
- `memory/signals.py` - Memory interactions (can be added)
- `subscriptions/signals.py` - Subscription events (can be added)

### Real-time Updates
For real-time notifications in the web interface:
1. Use WebSocket connections via Django Channels
2. Send notifications through WebSocket when created
3. Update UI notification counters in real-time

## Security Considerations

1. **Firebase Credentials**: Store securely as environment variables
2. **FCM Tokens**: Validate and sanitize device tokens
3. **User Permissions**: Ensure users can only access their own notifications
4. **Rate Limiting**: Implement rate limiting for notification creation
5. **Token Refresh**: Handle expired FCM tokens gracefully

## Deployment Notes

1. Install Firebase Admin SDK: `pip install firebase-admin`
2. Set up Firebase project and generate service account key
3. Configure environment variables
4. Run migrations: `python manage.py migrate`
5. Test notification system before going live

## Troubleshooting

### Common Issues
1. **Firebase not initialized**: Check FIREBASE_CREDENTIALS setting
2. **Notifications not sending**: Verify FCM device tokens are valid
3. **Database errors**: Ensure migrations are applied
4. **Permission errors**: Check user authentication and permissions

### Debug Commands
```bash
# Test notification system
python manage.py test_notifications

# Check Django configuration
python manage.py check

# View notification logs
tail -f logs/django.log
```

## Future Enhancements

1. **Notification Preferences**: User-configurable notification settings
2. **Rich Notifications**: Support for images, actions, and rich content
3. **Notification Analytics**: Track open rates and engagement
4. **Batch Notifications**: Bulk notification sending for announcements
5. **Email Fallback**: Send email notifications for offline users
6. **Custom Sounds**: User-configurable notification sounds
7. **Scheduled Notifications**: Support for delayed/scheduled notifications

## Dependencies

- `firebase-admin>=7.1.0`
- `django>=5.2.1`
- `djangorestframework>=3.15.0`
- `python-dotenv>=1.1.0`

## Conclusion

This notification system provides a robust, scalable foundation for real-time notifications in the Inspirit platform. It supports both in-app and push notifications with comprehensive API endpoints and automatic integration with platform events.
