"""Turns each old fixed photo tree (FamilyTree: 8 photo slots) into
FamilyMember and FamilyRelation rows, keeping the uploaded photos.

Old layout: grandma1/grandpa1 above mom, grandma2/grandpa2 above dad,
brother and sister beside "me". A slot is converted when it has a photo;
mom/dad are also added (unnamed photo-less parents) when grandparents or
siblings hang under them.
"""
from django.db import migrations


def convert(apps, schema_editor):
    FamilyTree = apps.get_model('memory', 'FamilyTree')
    FamilyMember = apps.get_model('memory', 'FamilyMember')
    FamilyRelation = apps.get_model('memory', 'FamilyRelation')

    for tree in FamilyTree.objects.select_related('user'):
        owner = tree.user
        if FamilyMember.objects.filter(owner=owner).exists():
            continue  # already converted

        def photo(slot):
            value = getattr(tree, slot)
            return value.name if value else None

        if not any(photo(s) for s in (
            'grandma1', 'grandpa1', 'grandma2', 'grandpa2',
            'mom', 'dad', 'brother', 'sister',
        )):
            continue  # nothing was ever uploaded

        def member(name, gender, slot=None, is_me=False):
            return FamilyMember.objects.create(
                owner=owner,
                name=name,
                gender=gender,
                photo=photo(slot) if slot else None,
                is_me=is_me,
            )

        def parent(of, who):
            FamilyRelation.objects.create(
                owner=owner, from_member=who, to_member=of, kind='parent'
            )

        def spouses(a, b):
            first, second = sorted([a, b], key=lambda m: m.id)
            FamilyRelation.objects.create(
                owner=owner, from_member=first, to_member=second, kind='spouse'
            )

        me = member(owner.name or owner.username or 'Me', 'unknown', is_me=True)

        has_siblings = photo('brother') or photo('sister')
        needs_mom = photo('mom') or photo('grandma1') or photo('grandpa1') or has_siblings
        needs_dad = photo('dad') or photo('grandma2') or photo('grandpa2') or has_siblings

        mom = member('Mom', 'female', 'mom') if needs_mom else None
        dad = member('Dad', 'male', 'dad') if needs_dad else None
        for p in (mom, dad):
            if p:
                parent(me, p)
        if mom and dad:
            spouses(mom, dad)

        for child, ma_slot, pa_slot in ((mom, 'grandma1', 'grandpa1'), (dad, 'grandma2', 'grandpa2')):
            if not child:
                continue
            grandma = member('Grandma', 'female', ma_slot) if photo(ma_slot) else None
            grandpa = member('Grandpa', 'male', pa_slot) if photo(pa_slot) else None
            for g in (grandma, grandpa):
                if g:
                    parent(child, g)
            if grandma and grandpa:
                spouses(grandma, grandpa)

        for slot, name, gender in (('brother', 'Brother', 'male'), ('sister', 'Sister', 'female')):
            if photo(slot):
                sibling = member(name, gender, slot)
                for p in (mom, dad):
                    if p:
                        parent(sibling, p)


class Migration(migrations.Migration):

    dependencies = [
        ('memory', '0011_family_members'),
    ]

    operations = [
        migrations.RunPython(convert, migrations.RunPython.noop),
    ]
