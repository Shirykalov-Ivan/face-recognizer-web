"""One CPU provider per worker. No downloads or inference in HTTP requests."""

import json
import os
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
MODEL = "yunet-2023mar+sface-2021dec/align-v1"
FILES = ("face_detection_yunet_2023mar.onnx", "face_recognition_sface_2021dec.onnx")


class MissingWeights(Exception):
    pass


def verify(folder):
    expected = {
        name.split("/")[-1]: digest
        for digest, name in (
            line.split() for line in (ROOT / "manifest.sha256").read_text().splitlines()
        )
    }
    for name in FILES:
        try:
            with (folder / name).open("rb") as f:
                h = sha256()
                for b in iter(lambda: f.read(1024 * 1024), b""):
                    h.update(b)
        except OSError as exc:
            raise MissingWeights(f"Нет доступа к файлу {name}") from exc
        if h.hexdigest() != expected[name]:
            raise MissingWeights(f"Не совпадает SHA-256 файла {name}")


@dataclass(frozen=True)
class Detection:
    box: list
    quality: float
    vector: np.ndarray


def unit(values):
    v = np.asarray(values, dtype=np.float32).reshape(-1)
    n = np.linalg.norm(v)
    if v.shape != (128,) or not np.isfinite(n) or n < 1e-8:
        raise ValueError("Некорректный вектор SFace")
    return v / n


class FaceRecognitionProvider:
    def __init__(self, folder=ROOT / "models"):
        verify(folder)
        import cv2

        if not (4, 10) <= tuple(map(int, cv2.__version__.split(".")[:2])) < (5, 0):
            raise MissingWeights("Требуется OpenCV от 4.10 до 4.x")
        self.cv = cv2
        cv2.setNumThreads(1)
        self.detector = cv2.FaceDetectorYN.create(
            str(folder / FILES[0]),
            "",
            (320, 320),
            0.83,
            0.3,
            5000,
            cv2.dnn.DNN_BACKEND_OPENCV,
            cv2.dnn.DNN_TARGET_CPU,
        )
        self.encoder = cv2.FaceRecognizerSF.create(
            str(folder / FILES[1]),
            "",
            cv2.dnn.DNN_BACKEND_OPENCV,
            cv2.dnn.DNN_TARGET_CPU,
        )

    def detect(self, image):
        cv = self.cv
        factor = min(2048 / max(image.size), max(1, 320 / max(image.size)))
        if min(image.size) * min(1, factor) < 3:
            return []
        frame = cv.cvtColor(np.asarray(image), cv.COLOR_RGB2BGR)
        if factor != 1:
            frame = cv.resize(
                frame,
                None,
                fx=factor,
                fy=factor,
                interpolation=cv.INTER_AREA if factor < 1 else cv.INTER_LINEAR,
            )
        h, w = frame.shape[:2]
        self.detector.setInputSize((w, h))
        _, found = self.detector.detect(frame)
        out = []
        if found is None:
            return out
        for row in found:
            x, y, bw, bh = map(float, row[:4])
            left, t = max(0, x / w), max(0, y / h)
            r, b = min(1, (x + bw) / w), min(1, (y + bh) / h)
            if (r - left) * image.width < 3 or (b - t) * image.height < 3:
                continue
            aligned = self.encoder.alignCrop(frame, row)
            vector = unit(self.encoder.feature(aligned))
            sharp = cv.Laplacian(
                cv.cvtColor(aligned, cv.COLOR_BGR2GRAY), cv.CV_32F
            ).var()
            quality = (
                float(row[-1])
                * min(1, bw / factor / 55, bh / factor / 55)
                * min(1, float(sharp) / 35)
            )
            out.append(Detection([left, t, r - left, b - t], quality, vector))
        return out


@dataclass(frozen=True)
class Policy:
    group: float = 0.56
    separation: float = 0.06
    control: float = 0.44
    name: float = 0.6
    margin: float = 0.08
    calibrated: bool = False


def policy():
    path = os.environ.get("CALIBRATION")
    if not path:
        return Policy()
    d = json.loads(Path(path).read_text())
    if (
        not isinstance(d, dict)
        or d.get("model") != MODEL
        or d.get("validated") is not True
    ):
        raise ValueError("Нет проверенных порогов для данной версии модели")
    vals = [float(d[k]) for k in ("group", "separation", "control", "name", "margin")]
    if not all(0 < x < 1 for x in vals) or vals[2] > vals[0]:
        raise ValueError("Проверьте пороги")
    return Policy(*vals, calibrated=True)


def candidate(vector, examples, blocked, limits):
    if not limits.calibrated:
        return None
    scores = {}
    for employee, sample in examples:
        if employee not in blocked:
            scores[employee] = max(scores.get(employee, -1), float(sample @ vector))
    ranking = sorted(scores.items(), key=lambda x: -x[1])
    if not ranking or ranking[0][1] < limits.name:
        return None
    if len(ranking) > 1 and ranking[0][1] - ranking[1][1] < limits.margin:
        return None
    return ranking[0]


class GroupIndex:
    """Exact cosine search over actual representatives. Keep outliers as controls."""

    def __init__(self, limits):
        self.limits = limits
        self.samples = {}
        self.photos = {}
        self.representatives = {}
        self.controls = {}

    def load(self, rows):
        for row in rows:
            g = row["group_id"]
            self.photos.setdefault(g, set()).add(row["photo_id"])
            self.samples.setdefault(g, []).append(row["v"])
        for g in self.samples:
            self.refresh(g)

    def add(self, g, p, v):
        self.photos.setdefault(g, set()).add(p)
        self.samples.setdefault(g, []).append(v)
        self.refresh(g)

    def refresh(self, g):
        arr = np.array(self.samples[g])
        order = np.argsort(arr @ arr.mean(axis=0))
        self.representatives[g] = arr[order[-1]]
        self.controls[g] = arr[order[:4]]

    def choose(self, p, v):
        if not self.samples:
            return None
        keys = list(self.representatives)
        scores = np.array(list(self.representatives.values())) @ v
        order = np.argsort(scores)
        i = order[-1]
        g = keys[i]
        if p in self.photos[g] or scores[i] < self.limits.group:
            return None
        if len(order) > 1 and scores[i] - scores[order[-2]] < self.limits.separation:
            return None
        if (self.controls[g] @ v).min() < self.limits.control:
            return None
        return g
