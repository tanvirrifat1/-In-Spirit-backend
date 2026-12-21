import uuid

from django.db import models
from django.conf import settings

class Person(models.Model):
    # Creator of the memorial. Null only for rows created before ownership
    # existed and that could not be matched to a user.
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='persons',
        null=True,
        blank=True,
    )
    full_name = models.CharField(max_length=255)
    date_of_birth = models.DateField(null=True, blank=True)
    date_of_death = models.DateField(null=True, blank=True)
    description = models.TextField(blank=True)
    display_picture = models.ImageField(upload_to='person/display_pics/', null=True, blank=True)
    # 'public': anyone with the memorial's QR code / link can view it.
    privacy = models.CharField(
        max_length=10,
        choices=[('friends', 'Friends'), ('private', 'Private'), ('public', 'Anyone with the QR code')],
        default='private',
    )
    # Secret id used in the memorial's QR code / public link (not guessable,
    # unlike the numeric id).
    share_token = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)

# class FamilyTree(models.Model):
    """Old fixed photo tree (8 slots). Replaced by FamilyMember and
    FamilyRelation; kept so migration 0011 can convert existing trees."""
#     name = models.CharField(max_length=255)
#     created_at = models.DateTimeField(auto_now_add=True)
#     updated_at = models.DateTimeField(auto_now=True)
#     members = models.ManyToManyField(Person, related_name='family_trees')
#     relation= models.CharField(max_length=100, blank=True, null=True)

#     def __str__(self):
#         return self.name

class FamilyTree(models.Model):
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    grandma1 = models.ImageField(upload_to='family_tree/', null=True, blank=True)
    grandpa1 = models.ImageField(upload_to='family_tree/', null=True, blank=True)
    grandma2 = models.ImageField(upload_to='family_tree/', null=True, blank=True)
    grandpa2 = models.ImageField(upload_to='family_tree/', null=True, blank=True)
    mom = models.ImageField(upload_to='family_tree/', null=True, blank=True)
    dad = models.ImageField(upload_to='family_tree/', null=True, blank=True)
    brother = models.ImageField(upload_to='family_tree/', null=True, blank=True)
    sister = models.ImageField(upload_to='family_tree/', null=True, blank=True)

    def __str__(self):
        return str(self.user)


class FamilyMember(models.Model):
    """One person in a user's family tree. The tree is these people plus
    the FamilyRelation links between them; exactly one member per tree is
    the owner ("me")."""
    GENDERS = [
        ('male', 'Male'),
        ('female', 'Female'),
        ('other', 'Other'),
        ('unknown', 'Unknown'),
    ]

    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='family_members'
    )
    # Blank for an "Unknown parent" added to connect siblings.
    name = models.CharField(max_length=120, blank=True)
    photo = models.ImageField(upload_to='family_tree/', null=True, blank=True)
    gender = models.CharField(max_length=10, choices=GENDERS, default='unknown')
    birth_date = models.DateField(null=True, blank=True)
    death_date = models.DateField(null=True, blank=True)
    note = models.CharField(max_length=500, blank=True)
    is_me = models.BooleanField(default=False)
    # The person's memorial, if they have one.
    memorial = models.ForeignKey(
        Person, on_delete=models.SET_NULL, null=True, blank=True, related_name='family_members'
    )
    # The person's own account (a friend of the owner).
    linked_user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name='+'
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['id']
        constraints = [
            models.UniqueConstraint(
                fields=['owner'], condition=models.Q(is_me=True), name='one_me_per_family_tree'
            ),
        ]

    def __str__(self):
        return self.name or 'Unknown'


class FamilyRelation(models.Model):
    """A link in a family tree. Only two kinds are stored; children,
    siblings, grandparents and so on follow from them.
      parent: from_member is a parent of to_member.
      spouse: from_member and to_member are partners (stored lower id first).
    """
    KINDS = [('parent', 'Parent'), ('spouse', 'Spouse')]

    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='family_relations'
    )
    from_member = models.ForeignKey(
        FamilyMember, on_delete=models.CASCADE, related_name='relations_from'
    )
    to_member = models.ForeignKey(
        FamilyMember, on_delete=models.CASCADE, related_name='relations_to'
    )
    kind = models.CharField(max_length=10, choices=KINDS)

    class Meta:
        ordering = ['id']
        constraints = [
            models.UniqueConstraint(
                fields=['from_member', 'to_member', 'kind'], name='unique_family_relation'
            ),
        ]

    def __str__(self):
        return f'{self.from_member} {self.kind} {self.to_member}'


class Memory(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    person = models.ForeignKey(Person, on_delete=models.CASCADE)
    title = models.CharField(max_length=255)
    date_of_memory = models.DateField()
    description = models.TextField()
    qr_code = models.ImageField(upload_to='memory/qr_codes/', null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return self.title

class MemoryImage(models.Model):
    memory = models.ForeignKey(Memory, related_name='images', on_delete=models.CASCADE)
    image = models.ImageField(upload_to='memory_images/')



class MemorialManager(models.Model):
    """A family member the owner trusts to look after a memorial with them:
    they may edit its details (not who can see it) and remove condolences
    and memories others left on it. Deleting the memorial and its money stay
    with the owner. Managers are friends of the owner."""
    person = models.ForeignKey(Person, on_delete=models.CASCADE, related_name='managers')
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='managed_memorials'
    )
    added_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name='+'
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['created_at']
        constraints = [
            models.UniqueConstraint(fields=['person', 'user'], name='unique_memorial_manager'),
        ]

    def __str__(self):
        return f'{self.user} manages {self.person}'
