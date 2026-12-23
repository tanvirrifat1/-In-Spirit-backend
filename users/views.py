from rest_framework.views import APIView
from rest_framework import viewsets
from rest_framework.response import Response
from rest_framework import status, permissions, authentication
from rest_framework.decorators import action
from django.db.models import Q
from django.db import transaction
from .serializers import (
    RegistrationSerializer, OTPSerializer, ResendOTPSerializer, LoginSerializer,
    UpdateUserSerializer, DeleteUserSerializer, LogoutSerializer,
    PasswordResetRequestSerializer, PasswordResetSerializer, FriendRequestSerializer,
    FriendListSerializer, BlockedUserSerializer, PasswordResetConfirmSerializer,
    UserProfileSerializer, UserFriendDetailSerializer, PublicUserSerializer
)
from .models import User, OTP, FriendRequest, Friendlist, BlockedUser, UserReport, Feedback
from django.core.mail import EmailMultiAlternatives
from django.template.loader import render_to_string
from django.contrib.auth.tokens import default_token_generator
from django.conf import settings
from django.utils import timezone
from datetime import timedelta
from rest_framework_simplejwt.tokens import RefreshToken
from rest_framework.permissions import IsAuthenticated, AllowAny
from rest_framework.throttling import ScopedRateThrottle
from .access import users_who_blocked
from .social_auth import (
    SocialAuthError, fill_profile_from_google, user_for_claims,
    verify_apple_token, verify_google_token,
)
from subscriptions.access import is_subscribed
from rest_framework_simplejwt.token_blacklist.models import BlacklistedToken, OutstandingToken
from rest_framework_simplejwt.exceptions import TokenError, InvalidToken
from rest_framework_simplejwt.views import TokenRefreshView
from django.http import Http404
from django.contrib.auth.hashers import make_password
import logging

logger = logging.getLogger(__name__)

EMAIL_FAILED = 'We could not send the code to your email. Please try again in a moment.'


# Wording of each code email (subject, heading, intro, note).
CODE_EMAILS = {
    'verify': (
        'Verify your email',
        'Verify your email',
        'Welcome to Inspirit. Enter this code in the app to confirm your email address.',
        "If you didn't create an Inspirit account, you can ignore this email.",
    ),
    'resend': (
        'Your new verification code',
        'Here is your new code',
        'You asked for a new verification code. Enter it in the app to confirm your email address.',
        "If you didn't ask for a new code, you can ignore this email.",
    ),
    'reset': (
        'Reset your password',
        'Reset your password',
        'We received a request to reset your Inspirit password. Enter this code in the app to choose a new one.',
        "If you didn't ask to reset your password, you can ignore this email; your password stays the same.",
    ),
}


def send_code_email(kind, code, email):
    """Sends a code email ([kind] is a key of CODE_EMAILS) as designed HTML
    with a plain-text version. Returns False (and logs) instead of raising."""
    subject, heading, intro, note = CODE_EMAILS[kind]
    minutes = OTP.LIFETIME_MINUTES
    context = {
        'heading': heading,
        'intro': intro,
        'note': note,
        'code': code,
        'minutes': minutes,
        'year': timezone.now().year,
    }
    text = (
        f'{heading}\n\n{intro}\n\nYour code: {code}\n'
        f'It expires in {minutes} minutes.\n\n{note}\n'
        'Never share this code with anyone.\n\n- Inspirit'
    )
    try:
        message = EmailMultiAlternatives(
            subject, text, settings.DEFAULT_FROM_EMAIL, [email]
        )
        message.attach_alternative(
            render_to_string('emails/code.html', context), 'text/html'
        )
        message.send()
        return True
    except Exception:
        logger.exception('Sending "%s" email failed', subject)
        return False


def is_profile_complete(user):
    """The app asks for name and username right after the account is created."""
    return bool(user.name and user.username)


def auth_response(user, message):
    """Tokens plus the flags the app uses to pick its first screen.

    verify: the email was confirmed with an OTP.
    profile_complete: name and username are set.
    is_subscribed: the user has a current subscription.

    Every sign-in (email, Google, Apple, first sign-in after verifying)
    goes through here, so this is where last_login is recorded.
    """
    from django.contrib.auth.models import update_last_login
    update_last_login(None, user)
    refresh = RefreshToken.for_user(user)
    return {
        'message': message,
        'access_token': str(refresh.access_token),
        'refresh_token': str(refresh),
        'verify': "yes" if user.is_verified else "no",
        'profile_complete': is_profile_complete(user),
        'is_subscribed': is_subscribed(user),
    }


class RegisterView(APIView):
    permission_classes = [AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = 'auth'

    def post(self, request):
        serializer = RegistrationSerializer(data=request.data)
        if serializer.is_valid():
            email = serializer.validated_data['email']
            # A pending registration (or reset) for this email is replaced.
            OTP.objects.filter(email__iexact=email).delete()
            otp_obj = OTP(email=email, password=make_password(serializer.validated_data['password']))
            otp_code = otp_obj.generate_otp()
            sent = send_code_email('verify', otp_code, email)
            if not sent:
                otp_obj.delete()
                return Response({'messages': EMAIL_FAILED}, status=status.HTTP_503_SERVICE_UNAVAILABLE)
            return Response({
                'message': 'OTP sent to email. Complete verification to finish registration.',
                'otp_id': otp_obj.id
            }, status=status.HTTP_201_CREATED)
        return Response({'messages': serializer.errors}, status=status.HTTP_400_BAD_REQUEST)

class VerifyOTPView(APIView):
    permission_classes = [AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = 'auth'

    def post(self, request):
        serializer = OTPSerializer(data=request.data)
        if serializer.is_valid():
            otp_code = serializer.validated_data['otp']
            email = serializer.validated_data['email']
            try:
                otp_obj = OTP.objects.get(email__iexact=email)
                if not otp_obj.is_valid():
                    return Response({'messages': 'OTP expired. Please request a new code.'}, status=status.HTTP_400_BAD_REQUEST)
                if otp_obj.otp_code != otp_code:
                    otp_obj.register_failed_attempt()
                    return Response({'messages': 'Invalid OTP or registration session.'}, status=status.HTTP_400_BAD_REQUEST)
                # Password reset codes have no password; they can't create an account.
                if not otp_obj.password or User.objects.filter(email__iexact=email).exists():
                    otp_obj.delete()
                    return Response({'messages': 'User already exists.'}, status=status.HTTP_400_BAD_REQUEST)
                user = User.objects.create(
                    email=email,
                    password=otp_obj.password,
                    is_active=True,
                    is_verified=True,  # the email was just confirmed with the OTP
                )
                otp_obj.delete()
                return Response(
                    auth_response(user, 'Email verified and user created successfully'),
                    status=status.HTTP_200_OK,
                )
            except OTP.DoesNotExist:
                return Response({'messages': 'Invalid OTP or registration session.'}, status=status.HTTP_400_BAD_REQUEST)
        return Response({'messages': serializer.errors}, status=status.HTTP_400_BAD_REQUEST)

class ResendOTPView(APIView):
    permission_classes = [AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = 'auth'

    def post(self, request):
        serializer = ResendOTPSerializer(data=request.data)
        if serializer.is_valid():
            email = serializer.validated_data['email']
            # Only a pending registration (it holds the password) can be resent here.
            existing_otp = OTP.objects.filter(email__iexact=email).exclude(password='').first()
            if not existing_otp:
                return Response(
                    {"messages": "No registration session found for this email. Please sign up again."},
                    status=status.HTTP_404_NOT_FOUND
                )
            if existing_otp.created_at >= timezone.now() - timedelta(minutes=1):
                return Response(
                    {"messages": "Please wait a minute before requesting a new OTP"},
                    status=status.HTTP_429_TOO_MANY_REQUESTS
                )
            stored_password = existing_otp.password
            existing_otp.delete()
            otp = OTP(email=email, password=stored_password)
            otp_code = otp.generate_otp()
            sent = send_code_email('resend', otp_code, email)
            if not sent:
                return Response({'messages': EMAIL_FAILED}, status=status.HTTP_503_SERVICE_UNAVAILABLE)
            return Response({
                "message": "New OTP sent to email",
                "user_email": email
            }, status=status.HTTP_200_OK)
        return Response({'messages': serializer.errors}, status=status.HTTP_400_BAD_REQUEST)

class LoginView(APIView):
    permission_classes = [AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = 'auth'

    def post(self, request):
        serializer = LoginSerializer(data=request.data)
        if serializer.is_valid():
            user = serializer.validated_data['user']
            return Response(auth_response(user, "Login successful"), status=status.HTTP_200_OK)
        return Response({'messages': serializer.errors}, status=status.HTTP_400_BAD_REQUEST)

class UpdateUserView(APIView):
    permission_classes = [IsAuthenticated]

    def put(self, request):
        serializer = UpdateUserSerializer(request.user, data=request.data, partial=True)
        if serializer.is_valid():
            user = serializer.save()
            # Create a fresh serializer instance for the response to avoid serialization issues
            response_serializer = UpdateUserSerializer(user)
            return Response({
                "message": "User updated successfully",
                "user": response_serializer.data
            }, status=status.HTTP_200_OK)
        return Response({'messages': serializer.errors}, status=status.HTTP_400_BAD_REQUEST)

# Subscriptions Stripe may still bill; cancelled before an account is deleted.
_BILLABLE_STATUSES = ('active', 'trialing', 'past_due', 'unpaid', 'incomplete', 'paused')


def _cancel_stripe_subscriptions(user):
    """Cancels the user's live Stripe subscriptions. Raises StripeError when
    one can't be cancelled (the account is then kept, so billing can't
    continue for a deleted user). Ones Stripe no longer has are skipped."""
    live = list(user.subscriptions.filter(status__in=_BILLABLE_STATUSES))
    if not live:
        return
    import stripe
    stripe.api_key = settings.STRIPE_SECRET_KEY
    for sub in live:
        try:
            stripe.Subscription.delete(sub.stripe_subscription_id)
        except stripe.error.InvalidRequestError as e:
            if getattr(e, 'code', None) != 'resource_missing':
                raise


def _files_owned_by(user):
    """(storage, name) of every uploaded file that deleting [user] deletes:
    the user's own fields and those of every row removed with it."""
    from django.db import router
    from django.db.models import FileField
    from django.db.models.deletion import Collector

    collector = Collector(using=router.db_for_write(User))
    collector.collect([user])
    files = []
    for model, instances in collector.data.items():
        fields = [f for f in model._meta.concrete_fields if isinstance(f, FileField)]
        for obj in instances if fields else ():
            for field in fields:
                value = getattr(obj, field.attname)
                if value:
                    files.append((field.storage, str(value)))
    return files


class DeleteUserView(APIView):
    """Deletes the signed-in account and everything that belongs to it:
    cancels Stripe subscriptions, revokes every login, then removes the
    uploaded files once the delete is committed."""
    permission_classes = [IsAuthenticated]

    def post(self, request):
        serializer = DeleteUserSerializer(data=request.data, context={'request': request})
        if not serializer.is_valid():
            errors = serializer.errors
            first = next(iter(errors.values()))
            return Response(
                {'error': str(first[0] if isinstance(first, list) else first), 'messages': errors},
                status=status.HTTP_400_BAD_REQUEST,
            )

        user = request.user
        try:
            _cancel_stripe_subscriptions(user)
        except Exception as e:  # StripeError or a missing key
            logger.error(f"Account delete: could not cancel subscription for user {user.pk}: {e}")
            return Response(
                {'error': 'Your subscription could not be cancelled, so the account was not deleted. Please try again later.'},
                status=status.HTTP_400_BAD_REQUEST,
            )

        files = _files_owned_by(user)
        with transaction.atomic():
            # Sign out every device (the token rows outlive the user).
            for token in OutstandingToken.objects.filter(user=user):
                BlacklistedToken.objects.get_or_create(token=token)
            user.delete()

            def remove_files():
                for storage, name in files:
                    try:
                        storage.delete(name)
                    except Exception as e:
                        logger.warning(f"Account delete: could not remove {name}: {e}")
            transaction.on_commit(remove_files)

        return Response({"message": "User deleted successfully"}, status=status.HTTP_200_OK)

class LogoutView(APIView):
    permission_classes = [permissions.IsAuthenticated]

    def post(self, request):
        serializer = LogoutSerializer(data=request.data)
        if serializer.is_valid():
            refresh_token = serializer.validated_data['refresh']
            try:
                token = RefreshToken(refresh_token)
                token.blacklist()  # This is the correct way
                return Response({"message": "Logout successful"}, status=status.HTTP_200_OK)
            except TokenError as e:
                return Response({"messages": "Invalid or expired refresh token"}, status=status.HTTP_400_BAD_REQUEST)
        return Response({'messages': serializer.errors}, status=status.HTTP_400_BAD_REQUEST)

class PasswordResetRequestView(APIView):
    permission_classes = [AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = 'auth'

    def post(self, request):
        serializer = PasswordResetRequestSerializer(data=request.data)
        if serializer.is_valid():
            email = serializer.validated_data['email']
            try:
                user = User.objects.get(email__iexact=email, is_active=True)
                recent_otp = OTP.objects.filter(
                    email__iexact=email,
                    created_at__gte=timezone.now() - timedelta(minutes=1)
                ).exists()
                if recent_otp:
                    return Response(
                        {"messages": "Please wait a minute before requesting a new OTP"},
                        status=status.HTTP_429_TOO_MANY_REQUESTS
                    )
                OTP.objects.filter(email__iexact=email).delete()
                otp = OTP(email=email, password='')
                otp_code = otp.generate_otp()
                sent = send_code_email('reset', otp_code, user.email)
                if not sent:
                    otp.delete()
                    return Response({'messages': EMAIL_FAILED}, status=status.HTTP_503_SERVICE_UNAVAILABLE)
                return Response({
                    "message": "Password reset OTP sent to email"
                }, status=status.HTTP_200_OK)
            except User.DoesNotExist:
                # Same answer as success so the endpoint can't be used to
                # find out which emails have an account.
                return Response({
                    "message": "Password reset OTP sent to email"
                }, status=status.HTTP_200_OK)
        return Response({'messages': serializer.errors}, status=status.HTTP_400_BAD_REQUEST)
    
class PasswordResetConfirmView(APIView):
    permission_classes = [AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = 'auth'

    def post(self, request):
        serializer = PasswordResetConfirmSerializer(data=request.data)
        if serializer.is_valid():
            email = serializer.validated_data['email']
            otp_code = serializer.validated_data['otp']
            try:
                user = User.objects.get(email__iexact=email, is_active=True)
                otp = OTP.objects.filter(email__iexact=email).latest('created_at')
                if not otp.is_valid():
                    return Response({"messages": "Invalid or expired OTP"}, status=status.HTTP_400_BAD_REQUEST)
                if otp.otp_code != otp_code:
                    otp.register_failed_attempt()
                    return Response({"messages": "Invalid or expired OTP"}, status=status.HTTP_400_BAD_REQUEST)
                user.pass_reset = True
                user.pass_reset_expires_at = timezone.now() + timedelta(minutes=10)
                user.save(update_fields=['pass_reset', 'pass_reset_expires_at'])
                otp.delete()  # single use
                return Response({
                    "message": "OTP verified successfully. You can now reset your password.",
                    # Proves the code was verified; the reset step needs it.
                    # Tied to the current password, so it works only once.
                    "reset_token": default_token_generator.make_token(user),
                }, status=status.HTTP_200_OK)
            except (User.DoesNotExist, OTP.DoesNotExist):
                return Response({"messages": "Invalid OTP or user not found"}, status=status.HTTP_400_BAD_REQUEST)
        return Response({'messages': serializer.errors}, status=status.HTTP_400_BAD_REQUEST)

class PasswordResetView(APIView):
    permission_classes = [AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = 'auth'

    def post(self, request):
        serializer = PasswordResetSerializer(data=request.data)
        if serializer.is_valid():
            from django.contrib.auth.password_validation import validate_password
            from django.core.exceptions import ValidationError as DjangoValidationError

            email = serializer.validated_data['email']
            password = serializer.validated_data['password']
            reset_token = request.data.get('reset_token') or ''
            try:
                user = User.objects.get(email__iexact=email, is_active=True)
                window_open = (
                    user.pass_reset
                    and user.pass_reset_expires_at is not None
                    and timezone.now() <= user.pass_reset_expires_at
                )
                if window_open and not default_token_generator.check_token(user, reset_token):
                    # Knowing the email is not enough: the token from the
                    # verified code is required.
                    return Response({"messages": "Your reset session has expired. Please request a new code."}, status=status.HTTP_400_BAD_REQUEST)
                if window_open:
                    try:
                        validate_password(password, user)
                    except DjangoValidationError as e:
                        return Response({"messages": ' '.join(e.messages)}, status=status.HTTP_400_BAD_REQUEST)
                    user.set_password(password)
                    user.pass_reset = False  # Reset the flag after successful password reset
                    user.pass_reset_expires_at = None
                    user.save()
                    # Sign out every device (the account may have been taken).
                    for token in OutstandingToken.objects.filter(user=user):
                        BlacklistedToken.objects.get_or_create(token=token)
                    return Response({"message": "Password reset successfully"}, status=status.HTTP_200_OK)
                else:
                    return Response({"messages": "You need to verify OTP first before resetting password"}, status=status.HTTP_400_BAD_REQUEST)
            except User.DoesNotExist:
                return Response({"messages": "User not found"}, status=status.HTTP_400_BAD_REQUEST)
        return Response({'messages': serializer.errors}, status=status.HTTP_400_BAD_REQUEST)

class IsParticipant(permissions.BasePermission):
    def has_object_permission(self, request, view, obj):
        return obj.sender == request.user or obj.receiver == request.user

class FriendRequestListCreateView(APIView):
    permission_classes = [permissions.IsAuthenticated]
    
    def get(self, request):
        """List friend requests (sent and received)"""
        user = request.user
        friend_requests = FriendRequest.objects.filter(
            Q(sender=user) | Q(receiver=user)
        )
        serializer = FriendRequestSerializer(friend_requests, many=True, context={'request': request})
        return Response(serializer.data)
    
    def post(self, request):
        """Create a new friend request"""
        serializer = FriendRequestSerializer(data=request.data, context={'request': request})
        if serializer.is_valid():
            friend_request = serializer.save(sender=request.user, status='pending')
            try:
                from notifications.notification_utils import notify_friend_request_received
                notify_friend_request_received(friend_request)
            except Exception:
                pass  # a failed notification must not fail the request
            return Response(serializer.data, status=status.HTTP_201_CREATED)
        return Response({'messages': serializer.errors}, status=status.HTTP_400_BAD_REQUEST)

class FriendRequestDetailView(APIView):
    permission_classes = [permissions.IsAuthenticated, IsParticipant]
    
    def get_object(self, pk):
        try:
            friend_request = FriendRequest.objects.get(pk=pk)
        except FriendRequest.DoesNotExist:
            raise Http404
        # Only the sender or the receiver may see or change a request.
        self.check_object_permissions(self.request, friend_request)
        return friend_request
    
    def get(self, request, pk):
        """Get a specific friend request"""
        friend_request = self.get_object(pk)
        serializer = FriendRequestSerializer(friend_request, context={'request': request})
        return Response(serializer.data)
    
    def put(self, request, pk):
        """Requests are changed only through accept/reject."""
        self.get_object(pk)
        return Response(
            {'messages': 'Use the accept or reject endpoint to change a friend request.'},
            status=status.HTTP_405_METHOD_NOT_ALLOWED,
        )
    
    def delete(self, request, pk):
        """Delete a friend request"""
        friend_request = self.get_object(pk)
        friend_request.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)

class FriendRequestAcceptView(APIView):
    permission_classes = [permissions.IsAuthenticated]
    
    def post(self, request, pk):
        """Accept a friend request"""
        try:
            fr = FriendRequest.objects.get(pk=pk)
        except FriendRequest.DoesNotExist:
            return Response(status=status.HTTP_404_NOT_FOUND)
        
        if fr.receiver != request.user or fr.status != 'pending':
            return Response(status=status.HTTP_403_FORBIDDEN)
        
        fr.status = 'accepted'
        fr.save(update_fields=['status'])
        
        # Create mutual Friendlist entries
        Friendlist.objects.bulk_create([
            Friendlist(user=fr.sender, friends=fr.receiver),
            Friendlist(user=fr.receiver, friends=fr.sender),
        ], ignore_conflicts=True)
        try:
            from notifications.notification_utils import notify_friend_request_accepted
            notify_friend_request_accepted(fr)
        except Exception:
            pass
        
        return Response({'status': 'accepted'})

class FriendRequestRejectView(APIView):
    permission_classes = [permissions.IsAuthenticated]
    
    def post(self, request, pk):
        """Reject a friend request"""
        try:
            fr = FriendRequest.objects.get(pk=pk)
        except FriendRequest.DoesNotExist:
            return Response(status=status.HTTP_404_NOT_FOUND)
        
        if fr.receiver != request.user or fr.status != 'pending':
            return Response(status=status.HTTP_403_FORBIDDEN)
        
        fr.status = 'rejected'
        fr.save(update_fields=['status'])
        
        return Response({'status': 'rejected'})

class FriendListView(APIView):
    """
    /friends/ → list your friends and pending requests in a single list
    """
    permission_classes = [permissions.IsAuthenticated]
    
    def get(self, request):
        """List all friends and friend requests in a single list. First pending requests then accepted friends"""
        # Get pending friend requests received by the user
        pending_requests = FriendRequest.objects.filter(Q(receiver=request.user) | Q(sender=request.user), status='pending')
        
        # Get existing friends
        friends = Friendlist.objects.filter(user=request.user)
        
        # Create a unified list
        unified_list = []
        
        # Add pending requests first
        for req in pending_requests:
            if req.sender == request.user:
                status = 'sent'
                display_user = req.receiver
            else:
                status = 'received'
                display_user = req.sender
                
            unified_list.append({
                'id': req.id,
                'user_id': display_user.id,
                'username': display_user.username,
                'name': display_user.name,
                'profile_photo': request.build_absolute_uri(display_user.profile_photo.url) if display_user.profile_photo else None,
                'status': status,
                'created_at': req.created_at,
                'type': 'friend_request'
            })
        
        # Add accepted friends
        for friend in friends:
            unified_list.append({
                'id': friend.id,
                'user_id': friend.friends.id,
                'username': friend.friends.username,
                'name': friend.friends.name,
                'profile_photo': request.build_absolute_uri(friend.friends.profile_photo.url) if friend.friends.profile_photo else None,
                'status': 'friends',
                'created_at': friend.created_at,
                'type': 'friend'
            })
        
        return Response({
            'friends_and_requests': unified_list,
            'total_count': len(unified_list),
            'pending_count': len(pending_requests),
            'friends_count': len(friends)
        })

class BlockedUserListView(APIView):
    """
    /blocks/ → list blocked users
    """
    permission_classes = [permissions.IsAuthenticated]
    
    def get(self, request):
        """List all blocked users"""
        blocked_users = BlockedUser.objects.filter(user=request.user)
        serializer = BlockedUserSerializer(blocked_users, many=True)
        return Response(serializer.data)
    
    def post(self, request):
        """Block a user"""
        serializer = BlockedUserSerializer(data=request.data, context={'request': request})
        if serializer.is_valid():
            block = serializer.save(user=request.user)
            other = block.blocked_user
            # Blocking ends the friendship and any pending request.
            Friendlist.objects.filter(
                Q(user=request.user, friends=other) | Q(user=other, friends=request.user)
            ).delete()
            FriendRequest.objects.filter(
                status='pending',
                sender__in=[request.user, other],
                receiver__in=[request.user, other],
            ).delete()
            return Response(serializer.data, status=status.HTTP_201_CREATED)
        return Response({'messages': serializer.errors}, status=status.HTTP_400_BAD_REQUEST)

class BlockedUserDetailView(APIView):
    permission_classes = [permissions.IsAuthenticated]
    
    def get_object(self, pk):
        try:
            return BlockedUser.objects.get(pk=pk, user=self.request.user)
        except BlockedUser.DoesNotExist:
            raise Http404
    
    def get(self, request, pk):
        """Get a specific blocked user"""
        blocked_user = self.get_object(pk)
        serializer = BlockedUserSerializer(blocked_user)
        return Response(serializer.data)
    
    def put(self, request, pk):
        """Update a blocked user entry"""
        blocked_user = self.get_object(pk)
        serializer = BlockedUserSerializer(
            blocked_user, data=request.data, partial=True, context={'request': request}
        )
        if serializer.is_valid():
            serializer.save()
            return Response(serializer.data)
        return Response({'messages': serializer.errors}, status=status.HTTP_400_BAD_REQUEST)
    
    def delete(self, request, pk):
        """Unblock a user"""
        blocked_user = self.get_object(pk)
        blocked_user.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)
        
class _SocialLoginView(APIView):
    """Signs in with a Google or Apple ID token (see social_auth.py)."""
    permission_classes = [AllowAny]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = 'auth'
    provider_field = None

    def claims(self, request):
        raise NotImplementedError

    def name(self, request, claims):
        return None

    def fill_profile(self, user, claims):
        """Hook: pre-fill the profile from the provider's claims."""

    def post(self, request):
        try:
            claims = self.claims(request)
            user, created = user_for_claims(
                self.provider_field, claims, self.name(request, claims),
            )
        except SocialAuthError as e:
            return Response({'error': str(e)}, status=status.HTTP_400_BAD_REQUEST)
        self.fill_profile(user, claims)
        message = 'Account created successfully' if created else 'Login successful'
        return Response(auth_response(user, message), status=status.HTTP_200_OK)


class GoogleLoginView(_SocialLoginView):
    """POST {id_token}: the ID token from Google Sign-In."""
    provider_field = 'google_sub'

    def claims(self, request):
        return verify_google_token(request.data.get('id_token'))

    def name(self, request, claims):
        return claims.get('name')

    def fill_profile(self, user, claims):
        fill_profile_from_google(user, claims)


class AppleLoginView(_SocialLoginView):
    """POST {identity_token, nonce, name?}: Apple's identity token, the raw
    nonce whose SHA-256 the app gave Apple, and the name Apple shares only on
    the first sign-in."""
    provider_field = 'apple_sub'

    def claims(self, request):
        return verify_apple_token(
            request.data.get('identity_token'), request.data.get('nonce'),
        )

    def name(self, request, claims):
        name = request.data.get('name')
        return name.strip() if isinstance(name, str) and name.strip() else None


class AdminMeView(APIView):
    """GET /users/admin/me/ → the signed-in staff account, for the admin
    dashboard's sign-in. 403 for anyone who isn't staff."""
    permission_classes = [IsAuthenticated, permissions.IsAdminUser]

    def get(self, request):
        user = request.user
        return Response({
            'id': user.id,
            'name': user.name or user.username or user.email,
            'email': user.email,
            'is_superuser': user.is_superuser,
        }, status=status.HTTP_200_OK)


class UserProfileView(APIView):
    """
    View for getting and updating user profile
    GET: Returns current user's profile information
    PUT/PATCH: Updates current user's profile information
    """
    permission_classes = [IsAuthenticated]

    def get(self, request):
        """Get current user's profile"""
        serializer = UserProfileSerializer(request.user, context={'request': request})
        return Response(serializer.data, status=status.HTTP_200_OK)

    # def put(self, request):
    #     """Update current user's profile (full update)"""
    #     serializer = UserProfileSerializer(
    #         request.user, 
    #         data=request.data, 
    #         context={'request': request}
    #     )
    #     if serializer.is_valid():
    #         serializer.save()
    #         return Response({
    #             'message': 'Profile updated successfully',
    #             'user': serializer.data
    #         }, status=status.HTTP_200_OK)
    #     return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)

    # def patch(self, request):
    #     """Update current user's profile (partial update)"""
    #     serializer = UserProfileSerializer(
    #         request.user, 
    #         data=request.data, 
    #         partial=True,
    #         context={'request': request}
    #     )
    #     if serializer.is_valid():
    #         serializer.save()
    #         return Response({
    #             'message': 'Profile updated successfully',
    #             'user': serializer.data
    #         }, status=status.HTTP_200_OK)
    #     return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)


class UserFriendDetailView(APIView):
    """
    View for getting friend's profile details
    GET: Returns friend's profile information (limited)
    """
    permission_classes = [IsAuthenticated]

    def get_object(self, pk):
        """Get user object and verify friendship"""
        try:
            user = User.objects.get(pk=pk)
        except User.DoesNotExist:
            raise Http404("User not found")
        
        # Check if the requested user is a friend of the current user
        if not Friendlist.objects.filter(user=self.request.user, friends=user).exists():
            raise Http404("User not found or not in your friend list")
        
        return user

    def get(self, request, pk):
        """Get friend's profile details"""
        try:
            friend = self.get_object(pk)
            serializer = UserFriendDetailSerializer(friend, context={'request': request})
            return Response(serializer.data, status=status.HTTP_200_OK)
        
        except Http404 as e:
            return Response(
                {'messages': str(e)}, 
                status=status.HTTP_404_NOT_FOUND
            )
        except Exception:
            logger.exception('Friend profile %s failed', pk)
            return Response(
                {'messages': 'Something went wrong. Please try again.'},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR
            )

class AllUserProfiles(APIView):
    """
    GET: other users, each with friend_status ('friends' | 'sent' |
    'received' | 'none') and friend_request_id (the pending request).
    """
    permission_classes = [IsAuthenticated]

    def get(self, request):
        """Other app users: not yourself, not admin accounts, not users who blocked you."""
        users = (
            User.objects.filter(is_active=True, is_staff=False, is_superuser=False)
            .exclude(id=request.user.id)
            .exclude(id__in=users_who_blocked(request.user))
        )
        data = PublicUserSerializer(users, many=True, context={'request': request}).data

        # How the requester relates to each user, as on the public profile
        # (two queries for the whole list).
        friend_ids = set(
            Friendlist.objects.filter(user=request.user).values_list('friends_id', flat=True)
        )
        pending = {}
        for fr in FriendRequest.objects.filter(
            Q(sender=request.user) | Q(receiver=request.user), status='pending'
        ).only('id', 'sender_id', 'receiver_id'):
            if fr.sender_id == request.user.id:
                pending[fr.receiver_id] = ('sent', fr.id)
            else:
                pending[fr.sender_id] = ('received', fr.id)
        for item in data:
            uid = item['id']
            if uid in friend_ids:
                item['friend_status'], item['friend_request_id'] = 'friends', None
            else:
                item['friend_status'], item['friend_request_id'] = pending.get(uid, ('none', None))
        return Response(data, status=status.HTTP_200_OK)

class FriendRemoveView(APIView):
    """
    View for removing a friend
    DELETE: Removes a friend
    """
    permission_classes = [IsAuthenticated]

    def delete(self, request, pk):
        """Remove a friend"""
        try:
            # Friendships are stored in both directions; remove both.
            pair = Friendlist.objects.filter(
                Q(user=request.user, friends_id=pk) | Q(user_id=pk, friends=request.user)
            )
            if not pair.filter(user=request.user).exists():
                raise Friendlist.DoesNotExist
            pair.delete()
            return Response({'message': 'Friend removed successfully'}, status=status.HTTP_200_OK)
        except Friendlist.DoesNotExist:
            return Response({'messages': 'Friend not found'}, status=status.HTTP_404_NOT_FOUND)
        except Exception:
            logger.exception('Removing friend %s failed', pk)
            return Response({'messages': 'Something went wrong. Please try again.'}, status=status.HTTP_500_INTERNAL_SERVER_ERROR)

class SafeTokenRefreshView(TokenRefreshView):
    """Token refresh that answers 401 (not 500) when the token's user was deleted."""

    def post(self, request, *args, **kwargs):
        try:
            return super().post(request, *args, **kwargs)
        except User.DoesNotExist:
            raise InvalidToken('Token is invalid: user no longer exists')


def _visible_user_or_404(request, pk):
    """Active, non-admin user that the requester may see (no block either way)."""
    from .access import is_blocked_between
    try:
        user = User.objects.get(pk=pk, is_active=True, is_staff=False, is_superuser=False)
    except User.DoesNotExist:
        raise Http404('User not found')
    if user != request.user and is_blocked_between(request.user, user):
        raise Http404('User not found')
    return user


class PublicUserProfileView(APIView):
    """
    GET /users/<pk>/ → another user's public profile, plus how the requester
    relates to them:
      friend_status: 'self' | 'friends' | 'sent' | 'received' | 'none'
      friend_request_id: id of the pending request when 'sent' or 'received'
    """
    permission_classes = [IsAuthenticated]

    def get(self, request, pk):
        try:
            target = _visible_user_or_404(request, pk)
        except Http404 as e:
            return Response({'messages': str(e)}, status=status.HTTP_404_NOT_FOUND)

        data = PublicUserSerializer(target, context={'request': request}).data
        friend_status, request_id = 'none', None
        if target == request.user:
            friend_status = 'self'
        elif Friendlist.objects.filter(user=request.user, friends=target).exists():
            friend_status = 'friends'
        else:
            pending = FriendRequest.objects.filter(
                Q(sender=request.user, receiver=target) | Q(sender=target, receiver=request.user),
                status='pending',
            ).first()
            if pending:
                friend_status = 'sent' if pending.sender_id == request.user.id else 'received'
                request_id = pending.id
        data['friend_status'] = friend_status
        data['friend_request_id'] = request_id
        return Response(data, status=status.HTTP_200_OK)


class UserFriendsListView(APIView):
    """
    GET /users/<pk>/friends/ → the friends of user <pk> (public profile fields).
    Users blocked with the requester are left out.
    """
    permission_classes = [IsAuthenticated]

    def get(self, request, pk):
        from .access import blocked_user_ids
        try:
            target = _visible_user_or_404(request, pk)
        except Http404 as e:
            return Response({'messages': str(e)}, status=status.HTTP_404_NOT_FOUND)

        friends = (
            User.objects.filter(
                id__in=Friendlist.objects.filter(user=target).values('friends_id'),
                is_active=True,
            )
            .exclude(id__in=blocked_user_ids(request.user))
            .order_by('name', 'username')
        )
        serializer = PublicUserSerializer(friends, many=True, context={'request': request})
        return Response(serializer.data, status=status.HTTP_200_OK)


class ReportUserView(APIView):
    """
    Handle POST /users/report/ {"user_id", "reason", "details"?, "room_id"?}
    - reports another user for admins to review (one report per pair).
    """
    permission_classes = [IsAuthenticated]

    def post(self, request):
        user_id = request.data.get('user_id')
        reason = request.data.get('reason')
        if reason not in dict(UserReport.REASONS):
            return Response({'error': 'Pick a reason.'}, status=status.HTTP_400_BAD_REQUEST)
        try:
            reported = User.objects.get(pk=user_id)
        except (User.DoesNotExist, ValueError, TypeError):
            return Response({'error': 'User not found.'}, status=status.HTTP_404_NOT_FOUND)
        if reported.pk == request.user.pk:
            return Response({'error': 'You cannot report yourself.'}, status=status.HTTP_400_BAD_REQUEST)
        if UserReport.objects.filter(reporter=request.user, reported_user=reported).exists():
            return Response({'error': 'You have already reported this user.'}, status=status.HTTP_400_BAD_REQUEST)
        from chat.models import ChatRoom
        room = ChatRoom.objects.filter(pk=request.data.get('room_id'), participants=request.user).first() \
            if request.data.get('room_id') else None
        UserReport.objects.create(
            reporter=request.user,
            reported_user=reported,
            reason=reason,
            details=(request.data.get('details') or '')[:2000],
            room=room,
        )
        return Response({'message': 'User reported'}, status=status.HTTP_201_CREATED)


class FeedbackView(APIView):
    """
    Handle POST /users/feedback/ {"message"}
    - stores feedback about the app for admins to read (Django admin > Feedback).
    """
    permission_classes = [IsAuthenticated]

    def post(self, request):
        message = (request.data.get('message') or '').strip()
        if not message:
            return Response({'error': 'Please write your feedback first.'}, status=status.HTTP_400_BAD_REQUEST)
        if len(message) > 2000:
            return Response({'error': 'Feedback can be at most 2000 characters.'}, status=status.HTTP_400_BAD_REQUEST)
        Feedback.objects.create(user=request.user, message=message)
        return Response({'message': 'Thank you for your feedback.'}, status=status.HTTP_201_CREATED)


class ChangePasswordView(APIView):
    """
    Handle POST /users/password/change/ {"current_password", "new_password"}
    for the logged-in user. Accounts without a password (social login) set
    one without current_password. Other devices are signed out: all refresh
    tokens are blacklisted and this device gets a new pair.
    """
    permission_classes = [IsAuthenticated]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = 'auth'

    def post(self, request):
        from django.contrib.auth.password_validation import validate_password
        from django.core.exceptions import ValidationError as DjangoValidationError

        user = request.user
        current = request.data.get('current_password') or ''
        new = request.data.get('new_password') or ''
        if not new:
            return Response({'error': 'Enter a new password.'}, status=status.HTTP_400_BAD_REQUEST)
        if user.has_usable_password():
            if not user.check_password(current):
                return Response({'error': 'Current password is incorrect.'}, status=status.HTTP_400_BAD_REQUEST)
            if current == new:
                return Response({'error': 'The new password must be different from the current one.'}, status=status.HTTP_400_BAD_REQUEST)
        try:
            validate_password(new, user)
        except DjangoValidationError as e:
            return Response({'error': ' '.join(e.messages)}, status=status.HTTP_400_BAD_REQUEST)

        user.set_password(new)
        user.save(update_fields=['password'])

        # Sign out every session, then give this device a fresh pair.
        for token in OutstandingToken.objects.filter(user=user):
            BlacklistedToken.objects.get_or_create(token=token)
        refresh = RefreshToken.for_user(user)
        return Response({
            'message': 'Password changed',
            # Same keys as login.
            'access_token': str(refresh.access_token),
            'refresh_token': str(refresh),
        }, status=status.HTTP_200_OK)
