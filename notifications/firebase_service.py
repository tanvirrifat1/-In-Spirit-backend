import json
import logging
from typing import List, Dict, Optional
from django.conf import settings
from django.utils import timezone
import firebase_admin
from firebase_admin import credentials, messaging
from .models import FCMDevice, Notification

logger = logging.getLogger(__name__)

class FirebaseService:
    _instance = None
    _app = None

    def __new__(cls):
        if cls._instance is None:
            cls._instance = super().__new__(cls)
            cls._instance._initialize_firebase()
        return cls._instance

    def _initialize_firebase(self):
        """Initialize Firebase Admin SDK with JSON credentials"""
        if firebase_admin._apps:
            self._app = firebase_admin.get_app()
            return
        if not firebase_admin._apps:
            try:
                # Get Firebase credentials from settings
                firebase_creds = getattr(settings, 'FIREBASE_CREDENTIALS', None)
                
                if isinstance(firebase_creds, str) and firebase_creds.endswith('.json'):
                    try:
                        with open(firebase_creds) as fh:
                            kind = json.load(fh).get('type')
                    except Exception:
                        kind = None
                    if kind != 'service_account':
                        logger.error(
                            "FIREBASE_CREDENTIALS (%s) is not a service account key. "
                            "Download one from Firebase console > Project settings > "
                            "Service accounts; google-services.json will not work.",
                            firebase_creds,
                        )
                        self._app = None
                        return
                if firebase_creds:
                    if isinstance(firebase_creds, str):
                        # If it's a file path
                        cred = credentials.Certificate(firebase_creds)
                    elif isinstance(firebase_creds, dict):
                        # If it's a dictionary (JSON credentials)
                        cred = credentials.Certificate(firebase_creds)
                    else:
                        raise ValueError("FIREBASE_CREDENTIALS must be a file path or dictionary")
                    
                    self._app = firebase_admin.initialize_app(cred)
                    logger.info("Firebase Admin SDK initialized successfully")
                else:
                    logger.error("FIREBASE_CREDENTIALS not found in settings")
            except Exception as e:
                logger.error(f"Failed to initialize Firebase: {e}")
                self._app = None

    def send_notification(
        self, 
        user_tokens: List[str], 
        title: str, 
        body: str, 
        data: Optional[Dict] = None,
        notification_id: Optional[int] = None
    ) -> Dict:
        """Send FCM notification to multiple tokens"""
        if not self._app:
            logger.error("Firebase not initialized")
            return {"success": False, "error": "Firebase not initialized"}

        if not user_tokens:
            return {"success": False, "error": "No tokens provided"}

        try:
            # Prepare the message
            # FCM only accepts string values in the data payload.
            message_data = {
                str(k): (v if isinstance(v, str) else json.dumps(v) if isinstance(v, (dict, list)) else str(v))
                for k, v in (data or {}).items()
                if v is not None
            }
            if notification_id:
                message_data['notification_id'] = str(notification_id)

            # Create FCM message
            message = messaging.MulticastMessage(
                notification=messaging.Notification(
                    title=title,
                    body=body
                ),
                data=message_data,
                tokens=user_tokens,
                android=messaging.AndroidConfig(
                    priority='high',
                    notification=messaging.AndroidNotification(
                        channel_id='default',
                        priority='high'
                    )
                ),
                apns=messaging.APNSConfig(
                    payload=messaging.APNSPayload(
                        aps=messaging.Aps(
                            badge=1,
                            sound='default'
                        )
                    )
                )
            )

            # Send the message. send_multicast used Google's batch API, which
            # was shut down and is gone from firebase-admin 7.
            response = messaging.send_each_for_multicast(message)
            
            # Process response
            success_count = response.success_count
            failure_count = response.failure_count
            
            # Handle failed tokens
            failed_tokens = []
            dead_tokens = []
            if response.responses:
                for idx, resp in enumerate(response.responses):
                    if not resp.success:
                        failed_tokens.append(user_tokens[idx])
                        logger.warning(f"Failed to send to token {idx}: {resp.exception}")
                        # Only tokens FCM says are gone (app removed, token
                        # deleted at logout, other project). Errors like a
                        # missing APNs key or a timeout must not disable a
                        # working device.
                        if isinstance(resp.exception, (
                            messaging.UnregisteredError,
                            messaging.SenderIdMismatchError,
                        )):
                            dead_tokens.append(user_tokens[idx])

            # Deactivate invalid tokens
            if dead_tokens:
                FCMDevice.objects.filter(
                    registration_token__in=dead_tokens
                ).update(is_active=False)

            logger.info(f"FCM sent: {success_count} success, {failure_count} failures")
            
            return {
                "success": True,
                "success_count": success_count,
                "failure_count": failure_count,
                "failed_tokens": failed_tokens
            }

        except Exception as e:
            logger.error(f"Error sending FCM notification: {e}")
            return {"success": False, "error": str(e)}

    def send_to_user(
        self, 
        user, 
        title: str, 
        body: str, 
        data: Optional[Dict] = None,
        notification_id: Optional[int] = None
    ) -> Dict:
        """Send notification to all active devices of a user"""
        tokens = list(
            FCMDevice.objects.filter(
                user=user, 
                is_active=True
            ).values_list('registration_token', flat=True)
        )
        
        if not tokens:
            return {"success": False, "error": "No active devices found for user"}
        
        return self.send_notification(tokens, title, body, data, notification_id)

    def send_to_topic(
        self, 
        topic: str, 
        title: str, 
        body: str, 
        data: Optional[Dict] = None
    ) -> Dict:
        """Send notification to a topic"""
        if not self._app:
            return {"success": False, "error": "Firebase not initialized"}

        try:
            message = messaging.Message(
                notification=messaging.Notification(
                    title=title,
                    body=body
                ),
                data=data or {},
                topic=topic
            )

            response = messaging.send(message)
            logger.info(f"Successfully sent message to topic {topic}: {response}")
            return {"success": True, "message_id": response}

        except Exception as e:
            logger.error(f"Error sending to topic {topic}: {e}")
            return {"success": False, "error": str(e)}

# Singleton instance
firebase_service = FirebaseService()


def send_notification_to_user(
    recipient, 
    notification_type: str,
    title: str, 
    message: str,
    actor=None,
    target_object=None,
    extra_data: Dict = None
) -> Notification:
    """
    Create and send a notification to a user
    
    Args:
        recipient: User object who will receive the notification
        notification_type: Type of notification (from NOTIFICATION_TYPES)
        title: Notification title
        message: Notification message
        actor: User who triggered the notification (optional)
        target_object: Related object (Post, Comment, etc.) (optional)
        extra_data: Additional data for Firebase payload
    
    Returns:
        Notification object
    """
    from django.contrib.contenttypes.models import ContentType
    
    # Create notification in database
    notification_data = {
        'recipient': recipient,
        'notification_type': notification_type,
        'title': title,
        'message': message,
        'extra_data': extra_data or {}
    }
    
    if actor:
        notification_data['actor'] = actor
    
    if target_object:
        notification_data['target_content_type'] = ContentType.objects.get_for_model(target_object)
        notification_data['target_object_id'] = target_object.id
    
    notification = Notification.objects.create(**notification_data)
    
    # Send FCM notification
    fcm_data = {
        'type': notification_type,
        'notification_id': str(notification.id),
        **(extra_data or {})
    }
    
    result = firebase_service.send_to_user(
        user=recipient,
        title=title,
        body=message,
        data=fcm_data,
        notification_id=notification.id
    )
    
    # Update notification status
    if result.get('success'):
        notification.is_sent = True
        notification.sent_at = timezone.now()
        notification.save(update_fields=['is_sent', 'sent_at'])
        logger.info(f"Notification sent to {recipient.username}: {title}")
    else:
        logger.error(f"Failed to send notification to {recipient.username}: {result.get('error')}")
    
    return notification
