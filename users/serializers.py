from rest_framework import serializers
from .models import User, OTP, FriendRequest, Friendlist, BlockedUser
from django.contrib.auth import authenticate
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError as DjangoValidationError
from .access import are_friends, is_blocked_between
from subscriptions.access import is_subscribed


class LowerEmailField(serializers.EmailField):
    """Email compared case-insensitively: trimmed and lowercased on input."""

    def to_internal_value(self, data):
        return super().to_internal_value(data).strip().lower()


class RegistrationSerializer(serializers.ModelSerializer):
    email = LowerEmailField()
    password = serializers.CharField(write_only=True)
    confirm_password = serializers.CharField(write_only=True)

    class Meta:
        model = User
        fields = ['username', 'email', 'name', 'password', 'confirm_password']

    def validate(self, data):
        if data['password'] != data['confirm_password']:
            raise serializers.ValidationError({"confirm_password": "Passwords do not match"})
        if User.objects.filter(email__iexact=data['email']).exists():
            raise serializers.ValidationError({"email": "Email already in use"})
        # Same rules as password reset / change (length, common, numeric).
        try:
            validate_password(data['password'], User(email=data['email']))
        except DjangoValidationError as e:
            raise serializers.ValidationError({"password": list(e.messages)})
        return data

    def create(self, validated_data):
        # No user creation here; handled in view after OTP verification
        pass

class OTPSerializer(serializers.Serializer):
    otp = serializers.CharField(max_length=6, min_length=6)
    email = LowerEmailField()

class ResendOTPSerializer(serializers.Serializer):
    email = LowerEmailField()

class LoginSerializer(serializers.Serializer):
    email = LowerEmailField()
    password = serializers.CharField(write_only=True)

    def validate(self, data):
        # Accounts created before emails were lowercased may be mixed case.
        account = User.objects.filter(email__iexact=data['email']).first()
        user = None
        if account is not None:
            user = authenticate(email=account.email, password=data['password'])
        if user is None:
            raise serializers.ValidationError({"non_field_errors": "Invalid email or password"})
        data['user'] = user
        return data

class UpdateUserSerializer(serializers.ModelSerializer):
    """Profile fields only. The password changes through /password/change/
    (checks the current one, signs out other devices) and the email is the
    verified sign-in address, so neither can be set here."""

    class Meta:
        model = User
        fields = ['username', 'email', 'name', 'about', 'profile_photo', 'facebook_id', 'instagram_id', 'twitter_id', 'thread_id']
        read_only_fields = ['email']
        extra_kwargs = {
            'name': {'max_length': 150},
            'about': {'max_length': 1000},
        }

    def validate_username(self, value):
        if value is None:
            return value
        value = value.strip()
        if not value:
            raise serializers.ValidationError("Username cannot be blank.")
        if User.objects.filter(username__iexact=value).exclude(id=self.instance.id).exists():
            raise serializers.ValidationError("Username already in use")
        return value

class DeleteUserSerializer(serializers.Serializer):
    """Password accounts confirm with their password. Accounts made through
    social login have none, so they send confirm=true instead."""
    password = serializers.CharField(write_only=True, required=False, allow_blank=True)
    confirm = serializers.BooleanField(required=False, default=False)

    def validate(self, data):
        user = self.context['request'].user
        if user.has_usable_password():
            if not data.get('password'):
                raise serializers.ValidationError({"password": "Enter your password."})
            if not user.check_password(data['password']):
                raise serializers.ValidationError({"password": "Incorrect password"})
        elif not data.get('confirm'):
            raise serializers.ValidationError({"confirm": "Confirm that you want to delete your account."})
        return data

class LogoutSerializer(serializers.Serializer):
    refresh = serializers.CharField()

class PasswordResetRequestSerializer(serializers.Serializer):
    email = LowerEmailField()

class PasswordResetConfirmSerializer(serializers.Serializer):
    email = LowerEmailField()
    otp = serializers.CharField(max_length=6, min_length=6)

class PasswordResetSerializer(serializers.Serializer):
    email = LowerEmailField()
    password = serializers.CharField(write_only=True)
    confirm_password = serializers.CharField(write_only=True)

    def validate(self, data):
        if data['password'] != data['confirm_password']:
            raise serializers.ValidationError({"confirm_password": "Passwords do not match"})
        return data

class FriendRequestSerializer(serializers.ModelSerializer):
    sender   = serializers.StringRelatedField(read_only=True)
    receiver = serializers.PrimaryKeyRelatedField(queryset=User.objects.all())
    # Who sent the request, so clients can show a name and photo.
    sender_id = serializers.IntegerField(source='sender.id', read_only=True)
    sender_name = serializers.CharField(source='sender.name', read_only=True, default=None)
    sender_username = serializers.CharField(source='sender.username', read_only=True, default=None)
    sender_profile_photo = serializers.SerializerMethodField()

    class Meta:
        model = FriendRequest
        fields = [
            'id', 'sender', 'sender_id', 'sender_name', 'sender_username',
            'sender_profile_photo', 'receiver', 'status', 'created_at',
        ]
        read_only_fields = [
            'id', 'sender', 'sender_id', 'sender_name', 'sender_username',
            'sender_profile_photo', 'status', 'created_at',
        ]

    def get_sender_profile_photo(self, obj):
        photo = getattr(obj.sender, 'profile_photo', None)
        if not photo:
            return None
        request = self.context.get('request')
        return request.build_absolute_uri(photo.url) if request else photo.url

    def validate_receiver(self, receiver):
        if self.instance is not None:
            raise serializers.ValidationError("The receiver of a request cannot be changed.")
        request = self.context.get('request')
        sender = getattr(request, 'user', None)
        if sender is None:
            return receiver
        if receiver == sender:
            raise serializers.ValidationError("You cannot send a friend request to yourself.")
        if is_blocked_between(sender, receiver):
            raise serializers.ValidationError("You cannot send a friend request to this user.")
        if are_friends(sender, receiver):
            raise serializers.ValidationError("You are already friends.")
        if FriendRequest.objects.filter(
            status='pending',
            sender__in=[sender, receiver],
            receiver__in=[sender, receiver],
        ).exists():
            raise serializers.ValidationError("A friend request is already pending.")
        return receiver

class FriendListSerializer(serializers.ModelSerializer):
    friends = serializers.StringRelatedField()

    class Meta:
        model = Friendlist
        fields = ['id', 'user', 'friends', 'created_at']

class BlockedUserSerializer(serializers.ModelSerializer):
    blocked_user = serializers.PrimaryKeyRelatedField(queryset=User.objects.all())

    class Meta:
        model = BlockedUser
        fields = ['id', 'blocked_user', 'created_at']
        read_only_fields = ['id', 'created_at']

    def validate_blocked_user(self, blocked):
        if self.instance is not None and self.instance.blocked_user != blocked:
            raise serializers.ValidationError("Create a new block instead of changing this one.")
        request = self.context.get('request')
        user = getattr(request, 'user', None)
        if user is not None and self.instance is None:
            if blocked == user:
                raise serializers.ValidationError("You cannot block yourself.")
            if BlockedUser.objects.filter(user=user, blocked_user=blocked).exists():
                raise serializers.ValidationError("You have already blocked this user.")
        return blocked


class PublicUserSerializer(serializers.ModelSerializer):
    """What other users may see about a user (no email or private ids)."""
    friends_count = serializers.SerializerMethodField()
    is_friend = serializers.SerializerMethodField()

    class Meta:
        model = User
        fields = [
            'id', 'username', 'name', 'profile_photo', 'about',
            'is_verified', 'date_joined', 'friends_count', 'is_friend',
        ]
        read_only_fields = fields

    def get_friends_count(self, obj):
        return Friendlist.objects.filter(user=obj).count()

    def get_is_friend(self, obj):
        request = self.context.get('request')
        if request and request.user.is_authenticated and request.user != obj:
            return Friendlist.objects.filter(user=request.user, friends=obj).exists()
        return False


class UserProfileSerializer(serializers.ModelSerializer):
    """Serializer for user profile view and updates"""
    # Passwords change through /users/password/change/ (which checks the
    # current one); the profile update must not set them.
    friends_count = serializers.SerializerMethodField()
    has_password = serializers.SerializerMethodField()
    is_friend = serializers.SerializerMethodField()
    is_subscribed = serializers.SerializerMethodField()

    class Meta:
        model = User
        fields = [
            'id', 'username', 'name', 'email', 'profile_photo', 'about',
            'subscription_status', 'is_subscribed', 'is_verified', 'facebook_id',
            'instagram_id', 'twitter_id', 'thread_id', 'date_joined',
            'friends_count', 'is_friend', 'has_password'
        ]
        read_only_fields = ['id', 'email', 'date_joined', 'is_verified', 'friends_count', 'is_friend']

    def get_has_password(self, obj):
        """False for accounts made through social login (no password yet)."""
        return obj.has_usable_password()

    def get_is_subscribed(self, obj):
        return is_subscribed(obj)

    def get_friends_count(self, obj):
        """Get the number of friends for this user"""
        return Friendlist.objects.filter(user=obj).count()

    def get_is_friend(self, obj):
        """Check if the requesting user is friends with this user"""
        request = self.context.get('request')
        if request and request.user.is_authenticated and request.user != obj:
            return Friendlist.objects.filter(user=request.user, friends=obj).exists()
        return False

    # def validate(self, data):
    #     """Validate password confirmation if password is being updated"""
    #     password = data.get('password')
    #     confirm_password = data.get('confirm_password')
        
    #     if password and not confirm_password:
    #         raise serializers.ValidationError({"confirm_password": "This field is required when updating password."})
        
    #     if password and password != confirm_password:
    #         raise serializers.ValidationError({"confirm_password": "Passwords do not match."})
        
    #     return data

    # def update(self, instance, validated_data):
    #     """Update user profile"""
    #     # Remove password confirmation from validated data
    #     validated_data.pop('confirm_password', None)
        
    #     # Handle password update
    #     password = validated_data.pop('password', None)
    #     if password:
    #         instance.set_password(password)
        
    #     # Update other fields
    #     for attr, value in validated_data.items():
    #         setattr(instance, attr, value)
        
    #     instance.save()
    #     return instance


class UserFriendDetailSerializer(serializers.ModelSerializer):
    """Serializer for viewing friend details (limited information)"""
    friends_count = serializers.SerializerMethodField()
    mutual_friends_count = serializers.SerializerMethodField()
    is_friend = serializers.SerializerMethodField()
    friendship_date = serializers.SerializerMethodField()

    class Meta:
        model = User
        fields = [
            'id', 'username', 'name', 'profile_photo', 
            'subscription_status', 'facebook_id', 'instagram_id', 
            'twitter_id', 'thread_id', 'date_joined', 'friends_count',
            'mutual_friends_count', 'is_friend', 'friendship_date'
        ]
        read_only_fields = fields

    def get_friends_count(self, obj):
        """Get the number of friends for this user"""
        return Friendlist.objects.filter(user=obj).count()

    def get_mutual_friends_count(self, obj):
        """Get the number of mutual friends between requesting user and this user"""
        request = self.context.get('request')
        if request and request.user.is_authenticated and request.user != obj:
            # Get requesting user's friends
            user_friends = Friendlist.objects.filter(user=request.user).values_list('friends_id', flat=True)
            # Get target user's friends
            target_friends = Friendlist.objects.filter(user=obj).values_list('friends_id', flat=True)
            # Count mutual friends
            mutual_friends = set(user_friends).intersection(set(target_friends))
            return len(mutual_friends)
        return 0

    def get_is_friend(self, obj):
        """Check if the requesting user is friends with this user"""
        request = self.context.get('request')
        if request and request.user.is_authenticated and request.user != obj:
            return Friendlist.objects.filter(user=request.user, friends=obj).exists()
        return False

    def get_friendship_date(self, obj):
        """Get the date when friendship was established"""
        request = self.context.get('request')
        if request and request.user.is_authenticated and request.user != obj:
            friendship = Friendlist.objects.filter(user=request.user, friends=obj).first()
            if friendship:
                return friendship.created_at
        return None