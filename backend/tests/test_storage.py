import os
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
os.environ.setdefault("SECRET_KEY", "unit-tests-only")
import django

django.setup()

from archive.http import StorageStatus
from archive.management.commands import verify_storage
from archive.storage import store
from django.core.management import CommandError, call_command
from rest_framework.test import APIRequestFactory, force_authenticate


class StorageStatusTests(TestCase):
    def get(self, admin):
        request = APIRequestFactory().get("/api/v1/storage")
        user = SimpleNamespace(pk=42, is_authenticated=True, is_superuser=admin)
        force_authenticate(request, user=user)
        return StorageStatus.as_view()(request)

    @patch("archive.http.disk_usage")
    def test_only_administrator_sees_disk(self, usage):
        self.assertEqual(self.get(False).status_code, 403)
        usage.assert_not_called()
        usage.return_value = SimpleNamespace(total=100, used=70, free=25)
        with patch.dict(os.environ, {"MEDIA_BIND": "1"}):
            result = self.get(True)
        usage.assert_called_once_with(store.root)
        self.assertEqual(result.status_code, 200)
        self.assertEqual(
            result.data,
            {"total_bytes": 100, "used_bytes": 70, "free_bytes": 25, "mount": "bind"},
        )
        self.assertIn("no-store", result["Cache-Control"])
        with patch.dict(os.environ, {"MEDIA_BIND": ""}):
            self.assertEqual(self.get(True).data["mount"], "volume")

    @patch("archive.http.disk_usage", side_effect=OSError("/sensitive/path"))
    def test_unavailable_disk(self, usage):
        result = self.get(True)
        self.assertEqual(result.status_code, 503)
        self.assertNotIn("/sensitive/path", result.data["detail"])


class TransferTests(TestCase):
    def setUp(self):
        base = Path(self.enterContext(TemporaryDirectory()))
        self.source = base / "source"
        self.dest = base / "Диск 2"
        self.dest.mkdir()
        self.enterContext(patch.object(store, "root", self.source))
        self.objects = []
        for i, data in enumerate((b"original", b"preview", b"thumb", b"face")):
            key, digest = store.save([data])
            self.objects.append({"key": key, "digest": digest if not i else None})
        tx = self.enterContext(patch.object(verify_storage, "transaction"))
        self.db = tx.return_value.__enter__.return_value
        self.db.all.return_value = self.objects

    def verify(self, *args):
        call_command("verify_storage", *args, stdout=StringIO())

    def transfer(self):
        self.verify("--copy-to", str(self.dest))

    def test_all_keys_and_source_preserved(self):
        self.verify("--startup")
        self.transfer()
        for item in self.objects:
            original = store.path(item["key"])
            copy = self.dest / original.relative_to(self.source)
            self.assertEqual(original.read_bytes(), copy.read_bytes())
            self.assertFalse(original.samefile(copy))
        with patch.object(store, "root", self.dest):
            self.verify("--startup")
            self.verify()
        for call in self.db.all.call_args_list:
            self.assertTrue(call.args[0].lstrip().startswith("SELECT"))

    def test_existing_files_never_overwritten(self):
        other = self.dest / "keep"
        other.write_bytes(b"keep")
        with self.assertRaises(CommandError):
            self.transfer()
        self.assertEqual(other.read_bytes(), b"keep")

    def test_fail_closed_when_disk_is_empty(self):
        with patch.object(store, "root", self.dest), self.assertRaises(CommandError):
            self.verify("--startup")

    def test_corrupt_source(self):
        store.path(self.objects[0]["key"]).write_bytes(b"wrong")
        with self.assertRaises(CommandError):
            self.transfer()
        self.assertFalse(any(self.dest.iterdir()))

    def test_corrupt_copy(self):
        with patch.object(
            verify_storage, "file_digest", wraps=verify_storage.file_digest
        ) as digest:
            real_hash = verify_storage.sha256(b"original")
            digest.side_effect = [real_hash, verify_storage.sha256(b"damaged")]
            with self.assertRaisesRegex(CommandError, "сумма копии"):
                self.transfer()
        self.assertEqual(store.path(self.objects[0]["key"]).read_bytes(), b"original")

    def test_no_space(self):
        with (
            patch.object(
                verify_storage, "disk_usage", return_value=SimpleNamespace(free=0)
            ),
            self.assertRaisesRegex(CommandError, "Недостаточно места"),
        ):
            self.transfer()
        self.assertFalse(any(self.dest.iterdir()))

    def test_symlink_rejected(self):
        path = store.path(self.objects[1]["key"])
        path.unlink()
        path.symlink_to(store.path(self.objects[0]["key"]))
        with self.assertRaises(CommandError):
            self.transfer()
        self.assertFalse(any(self.dest.iterdir()))
