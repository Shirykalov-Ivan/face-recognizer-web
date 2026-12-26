from hashlib import file_digest

from django.core.management.base import BaseCommand, CommandError

from archive.db import transaction
from archive.storage import store


class Command(BaseCommand):
    def handle(self, *args, **kwargs):
        with transaction() as db:
            objects = db.all("""SELECT original AS key,digest FROM photos UNION ALL SELECT preview,NULL FROM photos WHERE preview IS NOT NULL
              UNION ALL SELECT thumb,NULL FROM photos WHERE thumb IS NOT NULL UNION ALL SELECT crop,NULL FROM faces""")
        live = set()
        for row in objects:
            path = store.path(row["key"])
            if not path.is_file():
                raise CommandError("Отсутствует объект хранилища")
            if row["digest"]:
                with path.open("rb") as f:
                    if file_digest(f, "sha256").hexdigest() != row["digest"]:
                        raise CommandError("Изменился оригинал")
            live.add(row["key"])
        extras = sum(
            1 for path in store.root.glob("??/" + "?" * 32) if path.name not in live
        )
        self.stdout.write(f"Проверено объектов {len(live)}. Без записи в БД {extras}")
