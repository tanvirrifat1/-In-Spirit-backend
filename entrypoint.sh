#!/bin/sh
set -e

# Run database migrations automatically on startup
echo "Applying database migrations..."
python manage.py migrate --noinput

# Collect static files for production
echo "Collecting static files..."
python manage.py collectstatic --noinput

# Create/update superuser if configured via environment variables
if [ -n "$DJANGO_SUPERUSER_EMAIL" ] && [ -n "$DJANGO_SUPERUSER_PASSWORD" ]; then
    echo "Configuring superuser ($DJANGO_SUPERUSER_EMAIL)..."
    python manage.py shell -c "
import os
from users.models import User

email = os.getenv('DJANGO_SUPERUSER_EMAIL')
password = os.getenv('DJANGO_SUPERUSER_PASSWORD')
username = os.getenv('DJANGO_SUPERUSER_USERNAME', email.split('@')[0])
name = os.getenv('DJANGO_SUPERUSER_NAME', 'Admin')

u, created = User.objects.get_or_create(email=email, defaults={'username': username, 'name': name})
u.set_password(password)
u.is_staff = True
u.is_superuser = True
u.is_active = True
u.is_verified = True
u.save()
if created:
    print(f'Superuser {email} created successfully.')
else:
    print(f'Superuser {email} updated successfully.')
"
fi

exec "$@"
