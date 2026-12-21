"""Give memorials created before ownership existed an owner.

Owner = the user who added the first memory to the memorial; failing that,
the user who left the first condolence. Memorials with neither stay without
an owner: they are hidden from everyone except staff, who can assign one in
the admin.
"""
from django.db import migrations


def assign_owners(apps, schema_editor):
    Person = apps.get_model('memory', 'Person')
    Memory = apps.get_model('memory', 'Memory')
    Condolence = apps.get_model('condolence', 'Condolence')

    for person in Person.objects.filter(user__isnull=True):
        first_memory = Memory.objects.filter(person=person).order_by('created_at').first()
        owner_id = first_memory.user_id if first_memory else None
        if owner_id is None:
            first_condolence = (
                Condolence.objects.filter(person=person).order_by('created_at').first()
            )
            owner_id = first_condolence.user_id if first_condolence else None
        if owner_id is not None:
            person.user_id = owner_id
            person.save(update_fields=['user'])


class Migration(migrations.Migration):

    dependencies = [
        ('memory', '0008_person_user'),
        ('condolence', '0002_condolence_person'),
    ]

    operations = [
        migrations.RunPython(assign_owners, migrations.RunPython.noop),
    ]
