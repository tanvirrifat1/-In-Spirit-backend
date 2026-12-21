from rest_framework import serializers
from .models import Memory, MemoryImage, Person
from subscriptions.access import check_upload

class PersonSerializer(serializers.ModelSerializer):
    # Override date fields to show formatted versions in output but accept raw dates for input
    date_of_birth = serializers.SerializerMethodField()
    date_of_death = serializers.SerializerMethodField()
    birth_year = serializers.SerializerMethodField()
    death_year = serializers.SerializerMethodField()
    user = serializers.PrimaryKeyRelatedField(read_only=True)
    is_owner = serializers.SerializerMethodField()
    # Owner or manager: may edit details and remove others' condolences
    # and memories (see MemorialManager).
    can_manage = serializers.SerializerMethodField()
    # Public link for the QR code; only while the memorial is shared with
    # anyone who has the code.
    share_url = serializers.SerializerMethodField()
    # Raw YYYY-MM-DD values (date_of_birth / date_of_death are formatted for
    # display), so clients can pre-fill edit forms.
    date_of_birth_iso = serializers.SerializerMethodField()
    date_of_death_iso = serializers.SerializerMethodField()
    
    class Meta:
        model = Person
        fields = [
            'id', 'user', 'is_owner', 'can_manage', 'full_name', 'date_of_birth', 'date_of_death',
            'date_of_birth_iso', 'date_of_death_iso',
            'birth_year', 'death_year', 'description', 'display_picture', 'privacy',
            'share_url',
        ]
        read_only_fields = ['id', 'user', 'is_owner', 'can_manage', 'date_of_birth_iso', 'date_of_death_iso', 'share_url']

    def validate_full_name(self, value):
        value = value.strip()
        if not value:
            raise serializers.ValidationError('Enter the name of the person.')
        return value

    def get_share_url(self, obj):
        if obj.privacy != 'public':
            return None
        request = self.context.get('request')
        path = f'/m/{obj.share_token}/'
        return request.build_absolute_uri(path) if request else path

    def get_date_of_birth_iso(self, obj):
        return obj.date_of_birth.isoformat() if obj.date_of_birth else None

    def get_date_of_death_iso(self, obj):
        return obj.date_of_death.isoformat() if obj.date_of_death else None

    def get_can_manage(self, obj):
        from .access import can_manage
        request = self.context.get('request')
        return bool(request and can_manage(request.user, obj))

    def get_is_owner(self, obj):
        request = self.context.get('request')
        return bool(request and request.user.is_authenticated and obj.user_id == request.user.id)

    def to_internal_value(self, data):
        """Handle input - accept raw date values for updating"""
        from datetime import datetime
        
        # Only read here, so no copy: QueryDict.copy() deep-copies uploads,
        # and a large photo (kept in a temp file) can't be copied (500).
        internal_data = data
        
        # Handle date_of_birth input
        if 'date_of_birth' in internal_data:
            date_str = internal_data['date_of_birth']
            if date_str:
                try:
                    # Parse the date string into a date object
                    if isinstance(date_str, str):
                        parsed_date = datetime.strptime(date_str, '%Y-%m-%d').date()
                        self._raw_date_of_birth = parsed_date
                    else:
                        self._raw_date_of_birth = date_str
                except ValueError:
                    raise serializers.ValidationError({'date_of_birth': 'Date format must be YYYY-MM-DD'})
            else:
                self._raw_date_of_birth = None
        
        # Handle date_of_death input  
        if 'date_of_death' in internal_data:
            date_str = internal_data['date_of_death']
            if date_str:
                try:
                    # Parse the date string into a date object
                    if isinstance(date_str, str):
                        parsed_date = datetime.strptime(date_str, '%Y-%m-%d').date()
                        self._raw_date_of_death = parsed_date
                    else:
                        self._raw_date_of_death = date_str
                except ValueError:
                    raise serializers.ValidationError({'date_of_death': 'Date format must be YYYY-MM-DD'})
            else:
                self._raw_date_of_death = None
            
        value = super().to_internal_value(internal_data)
        self._check_dates()
        return value

    def _check_dates(self):
        """Neither date in the future, and death not before birth. On a
        partial update the stored value stands in for the one not sent."""
        from datetime import date
        birth = getattr(self, '_raw_date_of_birth',
                        self.instance.date_of_birth if self.instance else None)
        death = getattr(self, '_raw_date_of_death',
                        self.instance.date_of_death if self.instance else None)
        today = date.today()
        errors = {}
        if birth and birth > today:
            errors['date_of_birth'] = 'Date of birth cannot be in the future.'
        if death and death > today:
            errors['date_of_death'] = 'Date of death cannot be in the future.'
        if birth and death and death < birth:
            errors['date_of_death'] = 'Date of death cannot be before the date of birth.'
        if errors:
            raise serializers.ValidationError(errors)

    def update(self, instance, validated_data):
        """Custom update to handle date fields"""
        # Update date_of_birth if provided
        if hasattr(self, '_raw_date_of_birth'):
            instance.date_of_birth = self._raw_date_of_birth
            
        # Update date_of_death if provided
        if hasattr(self, '_raw_date_of_death'):
            instance.date_of_death = self._raw_date_of_death
            
        # Update other fields normally
        for attr, value in validated_data.items():
            if attr not in ['date_of_birth', 'date_of_death']:
                setattr(instance, attr, value)
                
        instance.save()
        return instance

    def create(self, validated_data):
        """Custom create to handle date fields"""
        # Handle date fields
        if hasattr(self, '_raw_date_of_birth'):
            validated_data['date_of_birth'] = self._raw_date_of_birth
            
        if hasattr(self, '_raw_date_of_death'):
            validated_data['date_of_death'] = self._raw_date_of_death
            
        return super().create(validated_data)

    def to_representation(self, instance):
        """Customize the output representation to show URL instead of file path"""
        data = super().to_representation(instance)
        
        # Convert display_picture to URL for output
        if instance.display_picture:
            request = self.context.get('request')
            if request:
                data['display_picture'] = request.build_absolute_uri(instance.display_picture.url)
            else:
                data['display_picture'] = instance.display_picture.url
        else:
            data['display_picture'] = None
            
        return data
    
    def get_date_of_birth(self, obj):
        if obj.date_of_birth:
            day = obj.date_of_birth.day
            # Add ordinal suffix (st, nd, rd, th)
            if 10 <= day % 100 <= 20:
                suffix = 'th'
            else:
                suffix = {1: 'st', 2: 'nd', 3: 'rd'}.get(day % 10, 'th')
            
            return obj.date_of_birth.strftime(f'%B {day}{suffix}, %Y')
        return None

    def get_date_of_death(self, obj):
        if obj.date_of_death:
            day = obj.date_of_death.day
            # Add ordinal suffix (st, nd, rd, th)
            if 10 <= day % 100 <= 20:
                suffix = 'th'
            else:
                suffix = {1: 'st', 2: 'nd', 3: 'rd'}.get(day % 10, 'th')
            
            return obj.date_of_death.strftime(f'%B {day}{suffix}, %Y')
        return None

    def get_birth_year(self, obj):
        if obj.date_of_birth:
            return obj.date_of_birth.year
        return None

    def get_death_year(self, obj):
        if obj.date_of_death:
            return obj.date_of_death.year
        return None

class MemoryImageSerializer(serializers.ModelSerializer):
    image = serializers.SerializerMethodField()
    
    class Meta:
        model = MemoryImage
        fields = ['id', 'image']
    
    def get_image(self, obj):
        if obj.image:
            request = self.context.get('request')
            if request:
                return request.build_absolute_uri(obj.image.url)
            return obj.image.url
        return None

class MemorySerializer(serializers.ModelSerializer):
    images = MemoryImageSerializer(many=True, read_only=True)
    person = PersonSerializer(read_only=True)
    qr_code = serializers.SerializerMethodField()
    user_name = serializers.SerializerMethodField()
    image_files = serializers.ListField(
        child=serializers.ImageField(max_length=1000000, allow_empty_file=False, use_url=False),
        write_only=True,
        required=False
    )

    class Meta:
        model = Memory
        fields = ['id', 'user', 'user_name', 'person', 'title', 'date_of_memory', 'description', 'images', 'image_files', 'qr_code', 'created_at', 'updated_at']
        read_only_fields = ['user', 'person', 'qr_code', 'created_at', 'updated_at']

    def get_user_name(self, obj):
        """Who added the memory, for "Added by ..."."""
        return obj.user.name or obj.user.username

    def get_qr_code(self, obj):
        if obj.qr_code:
            request = self.context.get('request')
            if request:
                return request.build_absolute_uri(obj.qr_code.url)
            return obj.qr_code.url
        return None

    def create(self, validated_data):
        image_files = validated_data.pop('image_files', [])
        check_upload(validated_data.get('user') or self.context['request'].user, image_files)
        memory = Memory.objects.create(**validated_data)
        for image in image_files:
            MemoryImage.objects.create(memory=memory, image=image)
        return memory

    def update(self, instance, validated_data):
        image_files = validated_data.pop('image_files', [])
        check_upload(instance.user, image_files)
        for attr, value in validated_data.items():
            setattr(instance, attr, value)
        instance.save()
        for image in image_files:
            MemoryImage.objects.create(memory=instance, image=image)
        return instance
