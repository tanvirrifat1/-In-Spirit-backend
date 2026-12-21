# Subscription System Usage Guide

## Overview
This improved subscription system provides a complete integration with Stripe for handling subscription payments, including webhooks for real-time status updates.

## Features Added

### 1. Enhanced Models
- **Plan**: Added interval, interval_count, trial_period_days, and is_active fields
- **Subscription**: Added comprehensive Stripe fields for better tracking
- **WebhookEvent**: Track processed webhook events to prevent duplicates

### 2. New API Endpoints

#### Plans
- `GET /subscriptions/plans/` - List all available plans

#### Subscriptions
- `POST /subscriptions/create-subscription/` - Create a new subscription
- `GET /subscriptions/subscriptions/` - List user's subscriptions
- `GET /subscriptions/subscriptions/{id}/` - Get specific subscription
- `DELETE /subscriptions/subscriptions/{id}/` - Cancel subscription

#### Checkout
- `GET /subscriptions/checkout-session/` - Get checkout session details

#### Webhooks
- `POST /subscriptions/webhooks/stripe/` - Stripe webhook endpoint

### 3. Webhook Events Handled
- `checkout.session.completed` - Payment successful
- `customer.subscription.created` - Subscription created
- `customer.subscription.updated` - Subscription updated
- `customer.subscription.deleted` - Subscription cancelled
- `invoice.payment_succeeded` - Payment successful
- `invoice.payment_failed` - Payment failed

## Setup Instructions

### 1. Database Migration
```bash
python manage.py makemigrations subscriptions
python manage.py migrate
```

### 2. Stripe Configuration
Add to your `settings.py`:
```python
STRIPE_PUBLISHABLE_KEY = 'pk_test_...'
STRIPE_SECRET_KEY = 'sk_test_...'
STRIPE_WEBHOOK_SECRET = 'whsec_...'
```

### 3. Webhook Setup
1. Go to your Stripe Dashboard
2. Navigate to Webhooks
3. Add endpoint: `https://yourdomain.com/subscriptions/webhooks/stripe/`
4. Select these events:
   - checkout.session.completed
   - customer.subscription.created
   - customer.subscription.updated
   - customer.subscription.deleted
   - invoice.payment_succeeded
   - invoice.payment_failed

## API Usage Examples

### Create Subscription
```python
# POST /subscriptions/create-subscription/
{
    "plan_id": 1
}

# Response
{
    "checkout_url": "https://checkout.stripe.com/c/pay/...",
    "session_id": "cs_..."
}
```

### List User Subscriptions
```python
# GET /subscriptions/subscriptions/
[
    {
        "id": 1,
        "user": 1,
        "user_email": "user@example.com",
        "plan": {
            "id": 1,
            "name": "Premium Plan",
            "price": "29.99",
            "interval": "month"
        },
        "status": "active",
        "current_period_start": "2024-01-01T00:00:00Z",
        "current_period_end": "2024-02-01T00:00:00Z",
        "is_active": true,
        "is_past_due": false
    }
]
```

### Cancel Subscription
```python
# DELETE /subscriptions/subscriptions/1/
# Response: 200 OK
{
    "message": "Subscription cancelled successfully."
}
```

## Frontend Integration

### 1. Basic Flow
1. User selects a plan
2. Frontend calls `/create-subscription/` with plan_id
3. Redirect user to returned `checkout_url`
4. Stripe handles payment
5. Webhooks update subscription status automatically

### 2. Check Payment Status
```javascript
// After successful checkout, get session details
const urlParams = new URLSearchParams(window.location.search);
const sessionId = urlParams.get('session_id');

fetch(`/subscriptions/checkout-session/?session_id=${sessionId}`)
    .then(response => response.json())
    .then(data => {
        if (data.session.payment_status === 'paid') {
            // Payment successful
            console.log('Payment successful!');
        }
    });
```

## Security Features

### 1. Authentication
- All subscription endpoints require authentication
- Users can only access their own subscriptions

### 2. Webhook Verification
- Verifies Stripe webhook signatures
- Prevents duplicate event processing
- Logs all webhook events for debugging

### 3. Error Handling
- Comprehensive error responses
- Proper HTTP status codes
- Detailed logging for debugging

## Admin Interface
Access Django admin to:
- Manage plans
- View subscription status
- Monitor webhook events
- Handle customer support issues

## Testing
Use Stripe test cards for testing:
- Success: 4242424242424242
- Decline: 4000000000000002
- Requires authentication: 4000002500003155

## Monitoring
Check logs for webhook processing:
- File: `stripe_webhooks.log`
- Console output for development
- Monitor webhook event processing in admin
