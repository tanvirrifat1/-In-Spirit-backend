"""Creates the default subscription plans.

    python manage.py seed_plans

Plans that already exist (same name) are left as they are, so edits made in
the admin are kept and running it again creates no duplicates. Stripe
products and prices are created on the first checkout of each plan.
"""
from decimal import Decimal

from django.core.management.base import BaseCommand

from subscriptions.models import Plan

PLANS = [
    {
        'name': 'Basic Monthly',
        'description': 'Up to 10 photos and 5 videos, with community access.',
        'price': Decimal('4.99'),
        'interval': 'month',
        'trial_period_days': 3,
        'photo_limit': 10,
        'video_limit': 5,
    },
    {
        'name': 'Premium Monthly',
        'description': 'Up to 50 photos and 20 videos, plus family tree collaboration.',
        'price': Decimal('9.99'),
        'interval': 'month',
        'trial_period_days': 7,
        'photo_limit': 50,
        'video_limit': 20,
    },
    {
        'name': 'Gold Annual',
        'description': 'All Premium features with unlimited photos and videos.',
        'price': Decimal('89.99'),
        'interval': 'year',
        'trial_period_days': None,
        'photo_limit': None,
        'video_limit': None,
    },
]


class Command(BaseCommand):
    help = 'Creates the default subscription plans (skips ones that exist).'

    def handle(self, *args, **options):
        for data in PLANS:
            values = {k: v for k, v in data.items() if k != 'name'}
            plan, created = Plan.objects.get_or_create(name=data['name'], defaults=values)
            self.stdout.write(f"{'Created' if created else 'Exists '}  {plan}")
