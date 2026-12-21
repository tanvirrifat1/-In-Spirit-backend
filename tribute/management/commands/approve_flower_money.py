from django.core.management.base import BaseCommand

from tribute.models import approve_due_money_requests


class Command(BaseCommand):
    help = 'Approve flower money requests nobody handled within 24 hours.'

    def handle(self, *args, **options):
        count = approve_due_money_requests()
        self.stdout.write(f'Approved {count} flower money request(s).')
