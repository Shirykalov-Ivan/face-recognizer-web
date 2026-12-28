import os
import re
from hashlib import file_digest, sha256
from pathlib import Path
from shutil import disk_usage
from tempfile import TemporaryFile

from django.core.management.base import BaseCommand, CommandError

from archive.db import transaction
from archive.storage import store


def check_writable(root):
    try:
        with TemporaryFile(dir=root) as probe:
            probe.write(b"ok")
            probe.flush()
            os.fsync(probe.fileno())
    except OSError as exc:
        raise CommandError(
            f"Нет доступа для записи в {root}. Проверьте диск и права UID {os.getuid()}."
        ) from exc


def shards(root):
    folders = []
    for folder in root.iterdir():
        if (
            not re.fullmatch("[0-9a-f]{2}", folder.name)
            or folder.is_symlink()
            or not folder.is_dir()
        ):
            raise CommandError("Хранилище содержит посторонние файлы или ссылки")
        folders.append(folder)
    return folders


def copy_media(source, target):
    """Run offline with all writers stopped. Never remove or overwrite files."""
    if (
        target.is_symlink()
        or not target.is_dir()
        or target.resolve().is_relative_to(source.resolve())
        or target.samefile(source)
        or any(target.iterdir())
    ):
        raise CommandError("Нужен отдельный пустой каталог назначения")
    check_writable(target)
    files = []
    size = 0
    for folder in shards(source):
        if folder.samefile(target):
            raise CommandError("Нельзя копировать архив внутрь себя")
        for path in folder.iterdir():
            if (
                not re.fullmatch(folder.name + "[0-9a-f]{30}", path.name)
                or path.is_symlink()
                or not path.is_file()
            ):
                raise CommandError("В хранилище найден посторонний объект или ссылка")
            files.append(path)
            size += path.stat().st_size
    if disk_usage(target).free < size:
        raise CommandError(f"Недостаточно места для копии объёмом {size} байт")
    for path in files:
        dest = target / path.parent.name / path.name
        dest.parent.mkdir(mode=0o700, exist_ok=True)
        digest = sha256()
        with path.open("rb") as src, dest.open("xb") as dst:
            for chunk in iter(lambda: src.read(1024 * 1024), b""):
                digest.update(chunk)
                dst.write(chunk)
            dst.flush()
            os.fsync(dst.fileno())
        with dest.open("rb") as check:
            if file_digest(check, "sha256").digest() != digest.digest():
                raise CommandError("Контрольная сумма копии не совпала с исходной")
    return len(files), size


class Command(BaseCommand):
    help = "Проверка хранилища и перенос в пустой каталог при остановленном приложении"

    def add_arguments(self, parser):
        mode = parser.add_mutually_exclusive_group()
        mode.add_argument("--startup", action="store_true")
        mode.add_argument("--copy-to", type=Path)

    def handle(self, *args, **kwargs):
        startup = kwargs["startup"]
        target = kwargs["copy_to"]
        if startup:
            check_writable(store.root)
            # Refuse unrelated user directories before allowing new uploads.
            shards(store.root)
        with transaction() as db:
            objects = db.all("""SELECT original AS key,digest FROM photos UNION ALL SELECT preview,NULL FROM photos WHERE preview IS NOT NULL
              UNION ALL SELECT thumb,NULL FROM photos WHERE thumb IS NOT NULL UNION ALL SELECT crop,NULL FROM faces""")
        live = set()
        for row in objects:
            path = store.path(row["key"])
            if path.parent.is_symlink() or path.is_symlink() or not path.is_file():
                raise CommandError(
                    "Отсутствует объект хранилища или обнаружена ссылка. Проверьте MEDIA_PATH."
                )
            if row["digest"] and not startup:
                with path.open("rb") as f:
                    if file_digest(f, "sha256").hexdigest() != row["digest"]:
                        raise CommandError("Изменился оригинал")
            live.add(row["key"])
        if startup:
            return
        if target is not None:
            count, size = copy_media(store.root, target)
            self.stdout.write(f"Скопировано и проверено {count} объектов, {size} байт")
        extras = sum(
            1 for path in store.root.glob("??/" + "?" * 32) if path.name not in live
        )
        self.stdout.write(f"Проверено объектов {len(live)}. Без записи в БД {extras}")
