"""Offline evaluation. Reads an uncompressed ORL tar stream or a single portrait."""

import hashlib
import io
import json
import re
import resource
import sys
import tarfile
import time
from itertools import combinations

import numpy as np
from archive.recognition import (
    MODEL,
    FaceRecognitionProvider,
    GroupIndex,
    Policy,
    candidate,
)
from PIL import Image, ImageOps


def measure(samples, start, params):
    gallery = [
        (i, v)
        for (i, k), v in samples.items()
        if start <= i < start + 10 and k <= 2 and v is not None
    ]
    index = GroupIndex(params)
    assignments = []
    correct = wrong = false = missing = unknown_missing = 0
    for k in range(3, 11):
        for i in range(start, start + 20):
            v = samples[i, k]
            known = i < start + 10
            choice = candidate(v, gallery, set(), params) if v is not None else None
            if known:
                if not choice:
                    missing += 1
                elif choice[0] == i:
                    correct += 1
                else:
                    wrong += 1
            elif choice:
                false += 1
            else:
                unknown_missing += 1
            if v is None:
                continue
            p = i * 100 + k
            g = index.choose(p, v) or p
            index.add(g, p, v)
            assignments.append((i, g))
    tp = fp = fn = 0
    for (i, g), (j, h) in combinations(assignments, 2):
        if g == h:
            if i == j:
                tp += 1
            else:
                fp += 1
        elif i == j:
            fn += 1
    return {
        "references": len(gallery),
        "known": 80,
        "correct": correct,
        "wrong": wrong,
        "missing": missing,
        "unknown": 80,
        "false": false,
        "unknown_no_candidate": unknown_missing,
        "grouped": len(assignments),
        "pairs_true": tp,
        "pairs_false": fp,
        "pairs_missed": fn,
        "groups": len(index.samples),
    }


def main():
    provider = FaceRecognitionProvider()
    if len(sys.argv) > 1:
        with Image.open(sys.argv[1]) as raw:
            im = ImageOps.exif_transpose(raw).convert("RGB")
        result = provider.detect(im)
        if not result or any(
            len(d.vector) != 128 or not np.isclose(np.linalg.norm(d.vector), 1)
            for d in result
        ):
            raise RuntimeError("Проверка не пройдена")
        print(
            "OK",
            MODEL,
            len(result),
            "лиц, норма",
            float(np.linalg.norm(result[0].vector)),
        )
        return
    start = time.monotonic()
    samples = {}
    hashes = set()
    with tarfile.open(fileobj=sys.stdin.buffer, mode="r|") as tar:
        for member in tar:
            m = re.fullmatch(r"(?:orl_faces/)?s(\d+)/(\d+)\.pgm", member.name)
            if not m or not member.isfile() or member.size > 100000:
                continue
            key = tuple(map(int, m.groups()))
            payload = tar.extractfile(member).read()
            digest = hashlib.sha256(payload).digest()
            if key in samples or digest in hashes:
                raise ValueError("Повтор снимка")
            hashes.add(digest)
            det = provider.detect(Image.open(io.BytesIO(payload)).convert("RGB"))
            samples[key] = (
                det[0].vector if len(det) == 1 and det[0].quality >= 0.35 else None
            )
    if samples.keys() != {(i, k) for i in range(1, 41) for k in range(1, 11)}:
        raise ValueError("Ожидается полный набор ORL из 40 серий по 10 кадров")
    elapsed = time.monotonic() - start
    # Maximize recall subject to no wrong merges or identities on the development partition.
    options = []
    for group in (0.44, 0.5, 0.56, 0.62):
        for name in (0.45, 0.5, 0.55, 0.6):
            limits = Policy(group, 0.06, group - 0.1, name, 0.08, True)
            dev = measure(samples, 1, limits)
            options.append(
                (
                    (
                        -dev["pairs_false"] - dev["false"] - dev["wrong"],
                        dev["correct"] + dev["pairs_true"],
                        group,
                        name,
                    ),
                    limits,
                    dev,
                )
            )
    _, chosen, dev = max(options, key=lambda row: row[0])
    result = measure(samples, 21, chosen)
    defaults = Policy()
    grouping = measure(samples, 21, defaults)
    print(
        json.dumps(
            {
                "model": MODEL,
                "opencv": provider.cv.__version__,
                "total": len(samples),
                "usable": sum(v is not None for v in samples.values()),
                "seconds": round(elapsed, 3),
                "max_rss_kib": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
                "defaults": vars(defaults),
                "default_grouping_held_out": {
                    k: v
                    for k, v in grouping.items()
                    if k.startswith(("group", "pairs_"))
                },
                "experimental": vars(chosen),
                "development": dev,
                "held_out": result,
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
