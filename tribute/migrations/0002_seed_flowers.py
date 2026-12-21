"""Mock flower catalog until there is an admin dashboard (edit in the
Django admin meanwhile)."""
from decimal import Decimal

from django.db import migrations

FLOWERS = [
    ('Red Rose', 'A single red rose for love and remembrance.', '5.00'),
    ('White Lily', 'Lilies for peace and the restored innocence of the soul.', '8.00'),
    ('Sunflower', 'Bright sunflowers to celebrate a warm life.', '6.00'),
    ('Tulip Bouquet', 'A bouquet of mixed spring tulips.', '15.00'),
    ('White Orchid', 'An orchid for everlasting love.', '20.00'),
    ('Memorial Wreath', 'A classic wreath of seasonal flowers.', '45.00'),
]


def seed(apps, schema_editor):
    FlowerItem = apps.get_model('tribute', 'FlowerItem')
    if FlowerItem.objects.exists():
        return
    for order, (name, description, price) in enumerate(FLOWERS):
        FlowerItem.objects.create(
            name=name, description=description, price=Decimal(price), sort_order=order
        )


def unseed(apps, schema_editor):
    FlowerItem = apps.get_model('tribute', 'FlowerItem')
    FlowerItem.objects.filter(name__in=[f[0] for f in FLOWERS]).delete()


class Migration(migrations.Migration):
    dependencies = [('tribute', '0001_initial')]
    operations = [migrations.RunPython(seed, unseed)]
