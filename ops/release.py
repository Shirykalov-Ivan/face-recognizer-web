"""Build the source ZIP from an explicit list, even outside a Git checkout."""

import argparse
import hashlib
import re
import tempfile
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

ROOT = Path(__file__).resolve().parents[1]
NAME = "employee-photo-web"
LIST = "ops/release-files.txt"
REQUIRED = {
    LIST,
    "LICENSE",
    "README.md",
    ".env.example",
    ".gitignore",
    ".gitattributes",
    "manifest.sha256",
    "compose.yaml",
    "ops/start.sh",
    "ops/init-db.sh",
    "models/face_detection_yunet_2023mar.onnx",
    "models/face_recognition_sface_2021dec.onnx",
    "licenses/SFace-Apache-2.0.txt",
    "licenses/YuNet-MIT.txt",
}
PRIVATE = {
    ".git",
    ".venv",
    ".qa-cache",
    "node_modules",
    "dist",
    "private",
    "backups",
    "certs",
    "media",
    "journal",
    "secrets",
    "uploads",
    "pgdata",
    "__pycache__",
}


def source(name):
    rel = Path(name)
    if (
        not name
        or rel.is_absolute()
        or rel.as_posix() != name
        or ".." in rel.parts
        or PRIVATE.intersection(rel.parts)
        or not re.fullmatch(r"[a-zA-Z0-9._/-]+", name)
        or (rel.name.startswith(".env") and name != ".env.example")
        or name == "config/thresholds.json"
    ):
        raise SystemExit(f"Недопустимый путь в перечне файлов: {name}")
    path = ROOT / rel
    if not path.is_file() or path.resolve() != path:
        raise SystemExit(f"Отсутствует обычный файл или найдена ссылка: {name}")
    return path


def inputs():
    names = source(LIST).read_text(encoding="utf-8").splitlines()
    if names != sorted(set(names)) or not REQUIRED.issubset(names):
        raise SystemExit("Проверьте сортировку, повторы и обязательные файлы в " + LIST)
    hashes = {}
    for line in source("manifest.sha256").read_text(encoding="utf-8").splitlines():
        digest, name = line.split()
        hashes[name] = digest
    if set(hashes) != {n for n in names if n.startswith(("models/", "licenses/"))}:
        raise SystemExit("Состав моделей и лицензий расходится с манифестом")
    for name in names:
        data = source(name).read_bytes()
        if name in hashes and hashlib.sha256(data).hexdigest() != hashes[name]:
            raise SystemExit(f"Неверная контрольная сумма: {name}")
        if name == ".env.example":
            for key in ("SECRET_KEY", "DB_PASSWORD", "APP_PASSWORD"):
                if not re.search(rf"^{key}=$", data.decode(), re.MULTILINE):
                    raise SystemExit(
                        f"В примере настроек требуется пустое значение {key}"
                    )
        if name not in hashes and (
            b"\x00" in data or re.search(rb"-----BEGIN [A-Z ]*PRIVATE KEY-----", data)
        ):
            raise SystemExit(f"Проверьте файл перед выпуском: {name}")
        yield name, data


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--check", action="store_true", help="Проверить файлы без сборки"
    )
    args = parser.parse_args()
    if args.check:
        count = sum(1 for _ in inputs())
        print(f"Проверено файлов: {count}")
        return
    out = ROOT / "dist"
    if out.is_symlink():
        raise SystemExit("Каталог dist не должен быть ссылкой")
    out.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out) as work:
        archive = Path(work) / (NAME + ".zip")
        with ZipFile(archive, "w") as bundle:
            for name, data in inputs():
                entry = ZipInfo(f"{NAME}/{name}")
                entry.create_system = 3
                entry.external_attr = (
                    0o100755 if name.endswith(".sh") else 0o100644
                ) << 16
                bundle.writestr(entry, data, compress_type=ZIP_DEFLATED)
        with archive.open("rb") as stream:
            digest = hashlib.file_digest(stream, "sha256").hexdigest()
        sums = archive.with_suffix(".zip.sha256")
        sums.write_text(f"{digest}  {archive.name}\n", encoding="ascii")
        archive.replace(out / archive.name)
        sums.replace(out / sums.name)
        print(f"Готово: dist/{archive.name} и dist/{sums.name}")


if __name__ == "__main__":
    main()
