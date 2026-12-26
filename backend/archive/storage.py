import hashlib
import os
import uuid
from io import BytesIO
from pathlib import Path

from PIL import Image, ImageOps, UnidentifiedImageError

from .db import require

MAX_BYTES = 25 * 1024 * 1024
MAX_PIXELS = 32_000_000


class Storage:
    def __init__(self):
        self.root = Path(os.environ.get("MEDIA_ROOT", "private"))

    def path(self, key):
        if not key or len(key) != 32 or not all(c in "0123456789abcdef" for c in key):
            raise ValueError("key")
        return self.root / key[:2] / key

    def save(self, chunks):
        key = uuid.uuid4().hex
        path = self.path(key)
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        size = 0
        digest = hashlib.sha256()
        try:
            with path.open("xb") as f:
                for chunk in chunks:
                    size += len(chunk)
                    require(size <= MAX_BYTES, "Больше 25 МБ", 413)
                    f.write(chunk)
                    digest.update(chunk)
                require(size > 0, "Пустой файл", 400)
                f.flush()
                os.fsync(f.fileno())
        except Exception:
            path.unlink(missing_ok=True)
            raise
        return key, digest.hexdigest()

    def jpeg(self, image, size):
        out = BytesIO()
        thumb = image.copy()
        thumb.thumbnail((size, size), Image.Resampling.BICUBIC)
        thumb.info.clear()
        thumb.save(out, "JPEG", quality=88)
        return self.save([out.getvalue()])[0]

    def delete(self, key):
        self.path(key).unlink(missing_ok=True)


store = Storage()


class InvalidImage(Exception):
    pass


def decode(path):
    try:
        with Image.open(path, formats=["JPEG", "PNG", "WEBP"]) as im:
            if im.width * im.height > MAX_PIXELS or getattr(im, "is_animated", False):
                raise InvalidImage("Лимит 32 Мп. Анимация не поддерживается.")
            im.load()
            return ImageOps.exif_transpose(im).convert("RGB")
    except (
        UnidentifiedImageError,
        ValueError,
        OSError,
        Image.DecompressionBombError,
        SyntaxError,
    ) as e:
        if isinstance(e, FileNotFoundError):
            raise
        raise InvalidImage(
            "Повреждённое изображение или неподдерживаемый формат"
        ) from e


def crop(im, box):
    x, y, w, h = box
    require(
        all(type(v) in (int, float) and 0 <= v <= 1 for v in box)
        and x + w <= 1.000001
        and y + h <= 1.000001
        and w * im.width >= 2
        and h * im.height >= 2,
        "Некорректная рамка",
        400,
    )
    return store.jpeg(
        im.crop((x * im.width, y * im.height, (x + w) * im.width, (y + h) * im.height)),
        256,
    )
