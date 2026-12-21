from rest_framework import serializers
from .models import Plan, Subscription

class PlanSerializer(serializers.ModelSerializer):
    class Meta:
        model = Plan
        fields = [
            'id', 'name', 'description', 'price', 'interval', 'interval_count',
            'trial_period_days', 'photo_limit', 'video_limit', 'is_active', 'created_at', 'updated_at'
        ]
        read_only_fields = ['id', 'created_at', 'updated_at']

class SubscriptionSerializer(serializers.ModelSerializer):
    plan = PlanSerializer(read_only=True)
    user_email = serializers.CharField(source='user.email', read_only=True)
    is_active = serializers.BooleanField(read_only=True)
    is_past_due = serializers.BooleanField(read_only=True)
    
    class Meta:
        model = Subscription
        fields = [
            'id', 'user', 'user_email', 'plan', 'stripe_subscription_id', 
            'stripe_customer_id', 'status', 'current_period_start',
            'current_period_end', 'trial_start', 'trial_end', 'cancel_at_period_end', 'canceled_at',
            'ended_at', 'start_date', 'end_date', 'is_active', 'is_past_due',
            'created_at', 'updated_at'
        ]
        read_only_fields = [
            'id', 'user', 'start_date', 'created_at', 'updated_at',
            'is_active', 'is_past_due'
        ]

class SubscriptionCreateSerializer(serializers.ModelSerializer):
    """Serializer for creating subscriptions"""
    plan_id = serializers.IntegerField(write_only=True)
    
    class Meta:
        model = Subscription
        fields = ['plan_id']
    
    def validate_plan_id(self, value):
        try:
            plan = Plan.objects.get(id=value, is_active=True)
            return value
        except Plan.DoesNotExist:
            raise serializers.ValidationError("Invalid or inactive plan selected.")
