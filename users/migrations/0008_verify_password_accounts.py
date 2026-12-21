"""is_verified now means "email confirmed with an OTP" (it used to follow the
subscription). Accounts with a password were created through the OTP signup,
so they are verified. Social-login accounts (unusable password) are left as is.
"""

from django.contrib.auth.hashers import UNUSABLE_PASSWORD_PREFIX
from django.db import migrations


def verify_password_accounts(apps, schema_editor):
    User = apps.get_model('users', 'User')
    (
        User.objects.filter(is_verified=False)
        .exclude(password='')
        .exclude(password__startswith=UNUSABLE_PASSWORD_PREFIX)
        .update(is_verified=True)
    )


class Migration(migrations.Migration):

    dependencies = [
        ('users', '0007_otp_attempts_user_pass_reset_expires_at'),
    ]

    operations = [
        migrations.RunPython(verify_password_accounts, migrations.RunPython.noop),
    ]
