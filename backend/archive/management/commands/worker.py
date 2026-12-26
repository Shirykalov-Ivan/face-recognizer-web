from django.core.management.base import BaseCommand

from archive.worker import run


class Command(BaseCommand):
    def add_arguments(self, parser):
        parser.add_argument("--once", action="store_true")

    def handle(self, *args, **kwargs):
        run(kwargs["once"])
