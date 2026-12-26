from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

import numpy as np
from archive.recognition import (
    FILES,
    ROOT,
    GroupIndex,
    MissingWeights,
    Policy,
    candidate,
    unit,
    verify,
)
from archive.storage import InvalidImage, decode
from PIL import Image


class RecognitionTests(TestCase):
    def test_hashes(self):
        verify(ROOT / "models")
        for bad in FILES:
            with TemporaryDirectory() as t:
                for f in FILES:
                    if f != bad:
                        (Path(t) / f).symlink_to(ROOT / "models" / f)
                with self.assertRaisesRegex(MissingWeights, bad):
                    verify(Path(t))
                (Path(t) / bad).write_bytes(b"incorrect")
                with self.assertRaisesRegex(MissingWeights, "SHA-256"):
                    verify(Path(t))

    def test_safe_vectors(self):
        for v in [np.zeros(128), np.ones(127), np.full(128, np.nan)]:
            with self.assertRaises(ValueError):
                unit(v)
        self.assertAlmostEqual(np.linalg.norm(unit(np.ones(128))), 1, places=5)

    def test_competitors(self):
        v, w = np.eye(128, dtype="float32")[:2]
        p = Policy(calibrated=True)
        self.assertEqual(candidate(v, [(1, v), (1, v), (2, w)], set(), p), (1, 1))
        self.assertIsNone(candidate(v, [(1, v), (2, v)], set(), p))
        self.assertIsNone(candidate(v, [(1, w)], set(), p))
        self.assertIsNone(candidate(v, [(1, v)], {1}, p))
        self.assertIsNone(candidate(v, [(1, v)], set(), Policy()))

    def test_group(self):
        v, w = np.eye(128, dtype="float32")[:2]
        g = GroupIndex(Policy())
        g.add(8, 5, v)
        self.assertIsNone(g.choose(5, v))
        self.assertEqual(g.choose(6, v), 8)
        g.add(8, 6, unit(v + w))
        self.assertIsNone(g.choose(7, w))
        g.add(9, 8, v)
        g.add(10, 9, v)
        self.assertIsNone(g.choose(9, v))

    def test_exif(self):
        with TemporaryDirectory() as t:
            p = Path(t) / "a"
            ex = Image.Exif()
            ex[274] = 6
            Image.new("RGB", (90, 40)).save(p, "JPEG", exif=ex)
            self.assertEqual(decode(p).size, (40, 90))
            p.write_bytes(b"bad")
            with self.assertRaises(InvalidImage):
                decode(p)
