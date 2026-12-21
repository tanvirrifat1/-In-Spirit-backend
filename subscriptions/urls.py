from django.urls import path
from .views import (
    PlanListView, 
    CreateSubscriptionView, 
    SubscriptionListView,
    SubscriptionDetailView,
    CheckoutSessionView,
    ConfirmSubscriptionView,
    CurrentSubscriptionView,
    StripeWebhookView
)

urlpatterns = [
    # Plan endpoints
    path('plans/', PlanListView.as_view(), name='plan-list'),
    
    # Subscription endpoints
    path('create-subscription/', CreateSubscriptionView.as_view(), name='create-subscription'),
    path('subscriptions/', SubscriptionListView.as_view(), name='subscription-list'),
    path('subscriptions/current/', CurrentSubscriptionView.as_view(), name='subscription-current'),
    path('subscriptions/confirm/', ConfirmSubscriptionView.as_view(), name='subscription-confirm'),
    path('subscriptions/<int:pk>/', SubscriptionDetailView.as_view(), name='subscription-detail'),
    
    # Checkout session endpoint
    path('checkout-session/', CheckoutSessionView.as_view(), name='checkout-session'),
    
    # Webhook endpoint
    path('webhooks/stripe/', StripeWebhookView.as_view(), name='stripe-webhook'),
]