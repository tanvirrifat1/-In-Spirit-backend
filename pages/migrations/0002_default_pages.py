from django.db import migrations

# The text the app showed when it was built into the app; edit it in Django admin.
PAGES = [
    ('about', 'About App', (
        'Inspirit is a place to remember the people you love. Create memorials, share memories '
        'and photos, and keep their stories alive with family and friends.\n\n'
        'Post tributes, send condolences, plan memorial events and chat with the people who share '
        'your memories. Memorials are private unless you choose to share them with your friends.'
    )),
    ('privacy', 'Privacy Policy', (
        '# 1. Information we collect\n'
        'Your account details (name, email, username and profile photo), the memorials, memories, '
        'posts, events and messages you create, and a device token used to send you notifications.\n\n'
        '# 2. How we use it\n'
        'To run the app: showing your content to the people you choose, delivering messages and '
        'notifications, and handling payments for paid plans through Stripe.\n\n'
        '# 3. Your choices\n'
        'Memorials are private unless you share them with friends. You can edit or delete your '
        'posts, block other users and delete your account at any time in the app.'
    )),
    ('terms', 'Terms of Use', (
        'By using Inspirit you agree to use it respectfully. Only share content you have the right '
        'to share, and do not post anything hateful, harassing, misleading or that invades someone '
        "else's privacy. You are responsible for what you post, and you can report posts that "
        'break these rules.\n\n'
        'We may remove content or suspend accounts that break these terms. You can delete your '
        'posts or your account at any time in the app. Paid plans renew automatically until you '
        'cancel them. These terms may change as the app changes; continuing to use the app means '
        'you accept the updated terms.'
    )),
]


def create_pages(apps, schema_editor):
    AppPage = apps.get_model('pages', 'AppPage')
    for slug, title, body in PAGES:
        AppPage.objects.get_or_create(slug=slug, defaults={'title': title, 'body': body})


class Migration(migrations.Migration):

    dependencies = [
        ('pages', '0001_initial'),
    ]

    operations = [
        migrations.RunPython(create_pages, migrations.RunPython.noop),
    ]
