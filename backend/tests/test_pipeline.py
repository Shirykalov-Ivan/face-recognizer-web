import os
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from archive import worker
from archive.db import Problem
from archive.recognition import FaceRecognitionProvider
from archive.storage import MAX_BYTES, InvalidImage, Storage, crop, decode
from PIL import Image


class MediaTests(TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.store = Storage()
        self.store.root = Path(temporary.name)

    def test_long_panorama_does_not_get_a_zero_sized_preview(self):
        for size in ((1, 10000), (10000, 1)):
            key = self.store.jpeg(Image.new("RGB", size), 520)
            with Image.open(self.store.path(key)) as im:
                self.assertEqual(sorted(im.size), [1, 520])

    def test_original_and_metadata(self):
        for fmt in ("JPEG", "PNG", "WEBP"):
            im = Image.new("RGB", (120, 80))
            exif = Image.Exif()
            exif[274] = 6
            exif[270] = "private description"
            buf = BytesIO()
            im.save(buf, fmt, exif=exif)
            obj, _ = self.store.save([buf.getvalue()])
            original = self.store.path(obj)
            normalized = decode(original)
            self.assertEqual(normalized.size, (80, 120))
            derivative = self.store.path(self.store.jpeg(normalized, 60))
            self.assertEqual(buf.getvalue(), original.read_bytes())
            with Image.open(derivative) as output:
                self.assertFalse(output.getexif())
                self.assertEqual(output.size, (40, 60))

    def test_empty_oversize_and_invalid(self):
        for chunks in ([], [b"x" * (MAX_BYTES + 1)]):
            with self.assertRaises(Problem):
                self.store.save(chunks)
        self.assertFalse(list(self.store.root.glob("*/*")))
        for key in ["../bad", "0" * 31, "z" * 32]:
            with self.assertRaises(ValueError):
                self.store.path(key)
        for box in [
            [1, 1, 0.1, 0.1],
            [float("nan"), 0, 1, 1],
            [0, 0, 0.001, 0.1],
            ["x", 0, 0.2, 0.3],
        ]:
            with self.assertRaises(Problem):
                crop(Image.new("RGB", (100, 100)), box)
        buf = BytesIO()
        Image.new("RGB", (4, 3)).save(buf, "GIF")
        key, _ = self.store.save([buf.getvalue()])
        with self.assertRaises(InvalidImage):
            decode(self.store.path(key))

    def test_fallback_and_empty(self):
        raw = BytesIO()
        Image.new("RGB", (80, 90)).save(raw, "PNG")
        key, _ = self.store.save([raw.getvalue()])
        with patch.object(worker, "store", self.store):
            p = {"original": key, "analysis": True}
            manual = worker.analyze(p, None, "Нет весов", None)
            self.assertEqual(
                (manual["status"], manual["error"]), ("manual", "Нет весов")
            )
            self.assertTrue(self.store.path(manual["preview"]).is_file())
            provider = FaceRecognitionProvider()
            self.assertEqual(worker.analyze(p, provider, "", None)["status"], "empty")
            self.assertEqual(provider.detect(Image.new("RGB", (1, 10000))), [])
            with patch.object(provider, "detect", side_effect=ValueError("private")):
                failed = worker.analyze(p, provider, "", None)
                self.assertEqual(failed["status"], "error")
                self.assertNotIn("private", failed["error"])
                p["analysis"] = False
                self.assertEqual(
                    worker.analyze(p, provider, "", None)["status"], "manual"
                )

    def test_bad_calibration_preserves_detector(self):
        path = self.store.root / "thresholds.json"
        with (
            patch.dict(os.environ, {"CALIBRATION": str(path)}),
            patch.object(worker, "FaceRecognitionProvider") as loader,
        ):
            for content in ("{", "[]", "{}", '{"model":"other","validated":true}'):
                path.write_text(content)
                provider, limits, reason = worker.initialize()
                self.assertIs(provider, loader.return_value)
                self.assertFalse(limits.calibrated)
                self.assertIn("порогов", reason)
