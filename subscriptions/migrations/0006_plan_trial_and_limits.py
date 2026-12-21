"""Basic gets a 3-day trial; upload limits per plan (Basic 10 photos /
5 videos, Premium 50 / 20, Gold unlimited). The made-up seed price ids
are cleared so real Stripe prices are created on the next checkout."""
from django.db import migrations

LIMITS = {'basic': (3, 10, 5), 'premium': (None, 50, 20), 'gold': (None, None, None)}


def forwards(apps, schema_editor):
    Plan = apps.get_model('subscriptions', 'Plan')
    for plan in Plan.objects.all():
        name = plan.name.lower()
        for tier, (trial, photos, videos) in LIMITS.items():
            if tier in name:
                if tier == 'basic':
                    plan.trial_period_days = trial
                plan.photo_limit = photos
                plan.video_limit = videos
                break
        if plan.stripe_price_id.startswith('price_inspirit_'):
            plan.stripe_price_id = ''
        plan.save()


class Migration(migrations.Migration):
    dependencies = [('subscriptions', '0005_plan_limits_and_cancel')]
    operations = [migrations.RunPython(forwards, migrations.RunPython.noop)]
