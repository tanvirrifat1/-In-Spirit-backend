from django.db import models


class AppPage(models.Model):
    """Text shown in the app's Settings: About App, Privacy Policy, Terms of Use.

    Edited in Django admin. `body` is plain text: paragraphs are separated by a
    blank line, and a line starting with "# " is shown as a heading.
    """
    ABOUT = 'about'
    PRIVACY = 'privacy'
    TERMS = 'terms'
    SLUGS = [
        (ABOUT, 'About App'),
        (PRIVACY, 'Privacy Policy'),
        (TERMS, 'Terms of Use'),
    ]

    slug = models.SlugField(max_length=30, unique=True, choices=SLUGS)
    title = models.CharField(max_length=100)
    body = models.TextField(help_text='Separate paragraphs with a blank line. Start a line with "# " for a heading.')
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['slug']

    def __str__(self):
        return self.title
