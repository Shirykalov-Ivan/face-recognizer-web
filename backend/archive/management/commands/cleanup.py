import json

from django.core.management.base import BaseCommand

from archive.db import transaction
from archive.lifecycle import delete, maintenance


class Command(BaseCommand):
    def add_arguments(self, parser):
        parser.add_argument("--replay")

    def handle(self, *args, **kwargs):
        if kwargs["replay"]:
            with open(kwargs["replay"]) as f, transaction() as db:
                for line in f:
                    a, kind, i = json.loads(line)
                    delete(db, a, 0, kind, i, replay=True)
        maintenance()
