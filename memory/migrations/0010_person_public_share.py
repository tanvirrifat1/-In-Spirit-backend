import uuid

from django.db import migrations, models


def fill_tokens(apps, schema_editor):
    Person = apps.get_model('memory', 'Person')
    for person in Person.objects.all():
        person.share_token = uuid.uuid4()
        person.save(update_fields=['share_token'])


class Migration(migrations.Migration):

    dependencies = [
        ('memory', '0009_assign_person_owners'),
    ]

    operations = [
        migrations.AlterField(
            model_name='person',
            name='privacy',
            field=models.CharField(
                choices=[('friends', 'Friends'), ('private', 'Private'), ('public', 'Anyone with the QR code')],
                default='private',
                max_length=10,
            ),
        ),
        # Added nullable first, filled with a unique token per row, then
        # made unique (a single default would give every row the same token).
        migrations.AddField(
            model_name='person',
            name='share_token',
            field=models.UUIDField(editable=False, null=True),
        ),
        migrations.RunPython(fill_tokens, migrations.RunPython.noop),
        migrations.AlterField(
            model_name='person',
            name='share_token',
            field=models.UUIDField(default=uuid.uuid4, editable=False, unique=True),
        ),
    ]
