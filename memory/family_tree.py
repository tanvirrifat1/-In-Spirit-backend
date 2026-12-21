"""Family tree API: people (FamilyMember) and the parent/spouse links
between them (FamilyRelation). Every change answers with the whole tree,
so the app just redraws what it gets back.

  GET    /api/family-tree/                   the tree (creates "me" on first use)
  POST   /api/family-tree/members/           add a person, optionally linked to
                                             one already in the tree
  PATCH  /api/family-tree/members/<id>/      edit (multipart for the photo)
  DELETE /api/family-tree/members/<id>/      remove (?cascade=1 also removes
                                             people left disconnected from "me")
  POST   /api/family-tree/relations/         link two people in the tree
  DELETE /api/family-tree/relations/<id>/    unlink
"""
from datetime import date

from django.db import transaction
from django.db.models import Q
from django.shortcuts import get_object_or_404
from rest_framework import serializers, status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from users.access import are_friends
from users.models import User

from .access import viewable_persons
from .models import FamilyMember, FamilyRelation

MAX_PARENTS = 2


# --------------------------------------------------------------- the tree

def _abs(request, file_field):
    if not file_field:
        return None
    return request.build_absolute_uri(file_field.url) if request else file_field.url


def _me(user):
    """The owner's own member, created the first time the tree is used."""
    me = FamilyMember.objects.filter(owner=user, is_me=True).first()
    if me is None:
        me = FamilyMember.objects.create(
            owner=user, name=user.name or user.username or 'Me', is_me=True
        )
    return me


def _member_json(member, request):
    """A member as the app draws it. "Me" and people linked to an account
    show that account's name/photo when they have none of their own."""
    account = member.owner if member.is_me else member.linked_user
    name = member.name
    photo = _abs(request, member.photo)
    if account is not None:
        name = name or account.name or account.username
        photo = photo or _abs(request, account.profile_photo)
    memorial = member.memorial
    return {
        'id': member.id,
        'name': name or '',
        'photo': photo,
        'has_own_photo': bool(member.photo),
        'gender': member.gender,
        'birth_date': member.birth_date.isoformat() if member.birth_date else None,
        'death_date': member.death_date.isoformat() if member.death_date else None,
        'note': member.note,
        'is_me': member.is_me,
        'memorial': {
            'id': memorial.id,
            'full_name': memorial.full_name,
            'display_picture': _abs(request, memorial.display_picture),
        } if memorial else None,
        'linked_user': {
            'id': member.linked_user.id,
            'name': member.linked_user.name,
            'username': member.linked_user.username,
            'profile_photo': _abs(request, member.linked_user.profile_photo),
        } if member.linked_user else None,
    }


def tree_json(user, request):
    me = _me(user)
    members = (
        FamilyMember.objects.filter(owner=user)
        .select_related('memorial', 'linked_user', 'owner')
    )
    relations = FamilyRelation.objects.filter(owner=user)
    return {
        'me': me.id,
        'members': [_member_json(m, request) for m in members],
        'relations': [
            {'id': r.id, 'from': r.from_member_id, 'to': r.to_member_id, 'kind': r.kind}
            for r in relations
        ],
    }


# ------------------------------------------------------- graph helpers

def _parent_ids(member_id):
    return list(
        FamilyRelation.objects.filter(to_member_id=member_id, kind='parent')
        .values_list('from_member_id', flat=True)
    )


def _spouse_ids(member_id):
    pairs = FamilyRelation.objects.filter(
        Q(from_member_id=member_id) | Q(to_member_id=member_id), kind='spouse'
    ).values_list('from_member_id', 'to_member_id')
    return [b if a == member_id else a for a, b in pairs]


def _descendant_ids(member_id):
    """Everyone below a member (children, grandchildren, ...)."""
    seen, todo = set(), [member_id]
    while todo:
        current = todo.pop()
        for child in FamilyRelation.objects.filter(
            from_member_id=current, kind='parent'
        ).values_list('to_member_id', flat=True):
            if child not in seen:
                seen.add(child)
                todo.append(child)
    return seen


def _connected_ids(owner, start_id):
    """Members reachable from start_id through any link."""
    links = {}
    for a, b in FamilyRelation.objects.filter(owner=owner).values_list(
        'from_member_id', 'to_member_id'
    ):
        links.setdefault(a, set()).add(b)
        links.setdefault(b, set()).add(a)
    seen, todo = {start_id}, [start_id]
    while todo:
        for nxt in links.get(todo.pop(), ()):
            if nxt not in seen:
                seen.add(nxt)
                todo.append(nxt)
    return seen


def _link(owner, a, b, kind):
    """Adds a relation after checking the family rules. For 'parent', a is
    the parent of b. Raises ValidationError with a readable message."""
    if a.id == b.id:
        raise serializers.ValidationError('A person cannot be related to themselves.')
    if kind == 'parent':
        if FamilyRelation.objects.filter(from_member=a, to_member=b, kind='parent').exists():
            return
        if len(_parent_ids(b.id)) >= MAX_PARENTS:
            raise serializers.ValidationError(f'{b.name or "This person"} already has two parents.')
        if a.id in _descendant_ids(b.id):
            raise serializers.ValidationError('That would make someone their own ancestor.')
        if a.id in _spouse_ids(b.id):
            raise serializers.ValidationError('Partners cannot also be parent and child.')
        FamilyRelation.objects.create(owner=owner, from_member=a, to_member=b, kind='parent')
    elif kind == 'spouse':
        first, second = sorted([a, b], key=lambda m: m.id)
        if FamilyRelation.objects.filter(from_member=first, to_member=second, kind='spouse').exists():
            return
        if (
            a.id in _parent_ids(b.id) or b.id in _parent_ids(a.id)
        ):
            raise serializers.ValidationError('A parent and child cannot be partners.')
        FamilyRelation.objects.create(owner=owner, from_member=first, to_member=second, kind='spouse')
    else:
        raise serializers.ValidationError('Unknown relation.')


# ----------------------------------------------------------- input

class MemberInput(serializers.Serializer):
    name = serializers.CharField(max_length=120, required=False, allow_blank=True)
    gender = serializers.ChoiceField(choices=FamilyMember.GENDERS, required=False)
    birth_date = serializers.DateField(required=False, allow_null=True)
    death_date = serializers.DateField(required=False, allow_null=True)
    note = serializers.CharField(max_length=500, required=False, allow_blank=True)
    photo = serializers.ImageField(required=False, allow_null=True)
    remove_photo = serializers.BooleanField(required=False, default=False)
    memorial = serializers.IntegerField(required=False, allow_null=True)
    linked_user = serializers.IntegerField(required=False, allow_null=True)

    def to_internal_value(self, data):
        # Multipart can't send null: an empty string clears these fields.
        if hasattr(data, 'get'):
            cleaned = {}
            for key in self.fields:
                if key in data:
                    value = data.get(key)
                    if value == '' and key in ('birth_date', 'death_date', 'memorial', 'linked_user'):
                        value = None
                    cleaned[key] = value
            data = cleaned
        return super().to_internal_value(data)

    def validate(self, attrs):
        birth, death = attrs.get('birth_date'), attrs.get('death_date')
        if birth and birth > date.today():
            raise serializers.ValidationError({'birth_date': 'Birth date cannot be in the future.'})
        if death and death > date.today():
            raise serializers.ValidationError({'death_date': 'Date of passing cannot be in the future.'})
        if birth and death and death < birth:
            raise serializers.ValidationError({'death_date': 'Date of passing is before the birth date.'})
        return attrs


def _apply(member, data, user):
    """Copies validated MemberInput onto a member (not saved)."""
    for key in ('name', 'gender', 'birth_date', 'death_date', 'note'):
        if key in data:
            setattr(member, key, (data[key] or '').strip() if key in ('name', 'note') else data[key])
    if data.get('remove_photo'):
        member.photo = None
    if data.get('photo'):
        member.photo = data['photo']
    if 'memorial' in data:
        pk = data['memorial']
        member.memorial = (
            get_object_or_404(viewable_persons(user), pk=pk) if pk else None
        )
    if 'linked_user' in data:
        pk = data['linked_user']
        if pk:
            other = get_object_or_404(User, pk=pk, is_active=True)
            if other.id == user.id or not are_friends(user, other):
                raise serializers.ValidationError({'linked_user': 'You can only link a friend.'})
            member.linked_user = other
        else:
            member.linked_user = None


def _error(exc):
    detail = exc.detail
    if isinstance(detail, dict):
        first = next(iter(detail.values()))
        message = first[0] if isinstance(first, list) else first
    elif isinstance(detail, list):
        message = detail[0]
    else:
        message = detail
    return Response({'error': str(message)}, status=status.HTTP_400_BAD_REQUEST)


# ------------------------------------------------------------ views

class FamilyTreeView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        return Response(tree_json(request.user, request))


# Two-step relations: (first step from the relative, role from there).
TWO_STEP = {
    'grandparent': ('parent', 'parent'),
    'aunt_uncle': ('parent', 'sibling'),
    'grandchild': ('child', 'child'),
}


class FamilyMemberListView(APIView):
    """POST: add a person. Optional `relative_of` (a member id) and `as`
    place them in the tree:
      parent | child | spouse | sibling, or
      grandparent | aunt_uncle (through one of the relative's parents) |
      grandchild (through one of the relative's children).
    For the two-step ones `via` names that parent/child; it may be left out
    when there is only one (or none: an unknown one is added).
    For a child, `other_parent` names the second parent (default: the
    relative's only partner, if there is exactly one)."""
    permission_classes = [IsAuthenticated]

    def post(self, request):
        user = request.user
        _me(user)
        form = MemberInput(data=request.data)
        try:
            form.is_valid(raise_exception=True)
        except serializers.ValidationError as e:
            return _error(e)

        relative = None
        role = request.data.get('as') or None
        if request.data.get('relative_of'):
            relative = get_object_or_404(FamilyMember, pk=request.data['relative_of'], owner=user)
            if role not in ('parent', 'child', 'spouse', 'sibling', *TWO_STEP):
                return Response({'error': 'Choose how they are related.'}, status=status.HTTP_400_BAD_REQUEST)
        if not (form.validated_data.get('name') or '').strip() and not form.validated_data.get('linked_user'):
            return Response({'error': 'Enter a name.'}, status=status.HTTP_400_BAD_REQUEST)

        try:
            with transaction.atomic():
                member = FamilyMember(owner=user)
                _apply(member, form.validated_data, user)
                member.save()
                if relative is not None:
                    if role in TWO_STEP:
                        step, then = TWO_STEP[role]
                        via = self._via(user, relative, step, request.data.get('via'))
                        self._place(user, member, via, then, None)
                    else:
                        self._place(user, member, relative, role, request.data.get('other_parent'))
        except serializers.ValidationError as e:
            return _error(e)
        return Response(tree_json(user, request), status=status.HTTP_201_CREATED)

    def _via(self, user, relative, step, via_id):
        """The relative's parent ('parent') or child ('child') to go through.
        With none, an unknown one is added; with several, `via` must say
        which."""
        ids = _parent_ids(relative.id) if step == 'parent' else [
            c for c in FamilyRelation.objects.filter(
                from_member=relative, kind='parent'
            ).values_list('to_member_id', flat=True)
        ]
        if via_id:
            if int(via_id) not in ids:
                raise serializers.ValidationError('Choose one of their parents or children.')
            return FamilyMember.objects.get(pk=via_id)
        if len(ids) == 1:
            return FamilyMember.objects.get(pk=ids[0])
        if ids:
            raise serializers.ValidationError('Choose which side of the family.')
        unknown = FamilyMember.objects.create(owner=user, name='')
        if step == 'parent':
            _link(user, unknown, relative, 'parent')
        else:
            _link(user, relative, unknown, 'parent')
        return unknown

    def _place(self, user, member, relative, role, other_parent_id):
        if role == 'parent':
            _link(user, member, relative, 'parent')
            # The relative's other parent becomes this one's partner.
            for other in _parent_ids(relative.id):
                if other != member.id:
                    _link(user, FamilyMember.objects.get(pk=other), member, 'spouse')
        elif role == 'child':
            _link(user, relative, member, 'parent')
            if other_parent_id:
                other = get_object_or_404(FamilyMember, pk=other_parent_id, owner=user)
                _link(user, other, member, 'parent')
            else:
                spouses = _spouse_ids(relative.id)
                if len(spouses) == 1:
                    _link(user, FamilyMember.objects.get(pk=spouses[0]), member, 'parent')
        elif role == 'spouse':
            _link(user, member, relative, 'spouse')
        elif role == 'sibling':
            parents = _parent_ids(relative.id)
            if not parents:
                # Siblings hang under a shared parent; add an unknown one.
                placeholder = FamilyMember.objects.create(owner=user, name='')
                _link(user, placeholder, relative, 'parent')
                parents = [placeholder.id]
            for pid in parents:
                _link(user, FamilyMember.objects.get(pk=pid), member, 'parent')


class FamilyMemberDetailView(APIView):
    permission_classes = [IsAuthenticated]

    def patch(self, request, pk):
        user = request.user
        member = get_object_or_404(FamilyMember, pk=pk, owner=user)
        form = MemberInput(data=request.data, partial=True)
        try:
            form.is_valid(raise_exception=True)
            data = dict(form.validated_data)
            if member.is_me:
                data.pop('linked_user', None)  # "me" is always the owner
            _apply(member, data, user)
        except serializers.ValidationError as e:
            return _error(e)
        if not member.name.strip() and not member.is_me and not member.linked_user:
            # Unknown parents may stay unnamed; others need a name.
            if FamilyRelation.objects.filter(from_member=member, kind='parent').count() == 0:
                return Response({'error': 'Enter a name.'}, status=status.HTTP_400_BAD_REQUEST)
        member.save()
        return Response(tree_json(user, request))

    def delete(self, request, pk):
        """Removes a person. Answers with the tree and `disconnected`: ids
        no longer connected to "me". With ?cascade=1 those are removed too."""
        user = request.user
        member = get_object_or_404(FamilyMember, pk=pk, owner=user)
        if member.is_me:
            return Response({'error': 'You cannot remove yourself.'}, status=status.HTTP_400_BAD_REQUEST)
        with transaction.atomic():
            member.delete()
            me = _me(user)
            connected = _connected_ids(user, me.id)
            loose = FamilyMember.objects.filter(owner=user).exclude(id__in=connected)
            if request.query_params.get('cascade') in ('1', 'true'):
                loose.delete()
                disconnected = []
            else:
                disconnected = list(loose.values_list('id', flat=True))
        data = tree_json(user, request)
        data['disconnected'] = disconnected
        return Response(data)


class FamilyRelationListView(APIView):
    """POST {from_member, to_member, kind}: for 'parent', from_member is the
    parent of to_member."""
    permission_classes = [IsAuthenticated]

    def post(self, request):
        user = request.user
        a = get_object_or_404(FamilyMember, pk=request.data.get('from_member'), owner=user)
        b = get_object_or_404(FamilyMember, pk=request.data.get('to_member'), owner=user)
        try:
            with transaction.atomic():
                _link(user, a, b, request.data.get('kind'))
        except serializers.ValidationError as e:
            return _error(e)
        return Response(tree_json(user, request), status=status.HTTP_201_CREATED)


class FamilyRelationDetailView(APIView):
    permission_classes = [IsAuthenticated]

    def delete(self, request, pk):
        relation = get_object_or_404(FamilyRelation, pk=pk, owner=request.user)
        relation.delete()
        return Response(tree_json(request.user, request))
