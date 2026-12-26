import os
import signal
import socket
import threading
import time
import uuid

import numpy as np

from .db import transaction
from .imports import add_face, changed, garbage, new_group
from .lifecycle import purge
from .recognition import (
    MODEL,
    FaceRecognitionProvider,
    GroupIndex,
    MissingWeights,
    Policy,
    candidate,
    policy,
)
from .storage import InvalidImage, crop, decode, store

LEASE = 90
ATTEMPTS = 4
NAME = socket.gethostname() + ":" + str(os.getpid())


def heartbeat(db, reason, limits):
    db.all(
        """INSERT INTO workers(name,reason,calibrated) VALUES(%s,%s,%s)
        ON CONFLICT(name) DO UPDATE SET seen=now(),reason=excluded.reason,calibrated=excluded.calibrated""",
        NAME,
        reason,
        limits.calibrated,
    )


def claim(db):
    job = db.one("""SELECT * FROM jobs WHERE NOT failed AND available<=now()
        ORDER BY available,id LIMIT 1 FOR UPDATE SKIP LOCKED""")
    if not job:
        return
    if job["attempts"] >= ATTEMPTS:
        db.all("UPDATE jobs SET failed=true,token=NULL WHERE id=%s", job["id"])
        if job["kind"] == "image":
            db.all(
                "UPDATE photos SET status='error',error='Превышено число попыток' WHERE id=%s AND generation=%s",
                job["target"],
                job["generation"],
            )
        return
    return db.get(
        """UPDATE jobs SET token=%s,attempts=attempts+1,available=clock_timestamp()+make_interval(secs=>%s)
        WHERE id=%s RETURNING *""",
        uuid.uuid4(),
        LEASE,
        job["id"],
    )


def renew(stop, j, reason, limits):
    while not stop.wait(LEASE / 3):
        with transaction() as db:
            heartbeat(db, reason, limits)
            if not db.one(
                """UPDATE jobs SET available=clock_timestamp()+make_interval(secs=>%s)
                WHERE id=%s AND token=%s AND available>clock_timestamp() RETURNING id""",
                LEASE,
                j["id"],
                j["token"],
            ):
                return


def vectors(db, a, condition, *args):
    rows = db.all(
        """SELECT f.id,f.group_id,f.employee_id,f.photo_id,v.features::text features
        FROM faces f JOIN embeddings v ON v.face_id=f.id
        WHERE f.archive_id=%s AND v.model=%s AND f.quality>=0.35 AND """
        + condition,
        a,
        MODEL,
        *args,
    )
    for r in rows:
        r["v"] = np.fromstring(r.pop("features").strip("[]"), sep=",", dtype=np.float32)
    return rows


def analyze(p, provider, reason, limits):
    try:
        im = decode(store.path(p["original"]))
    except InvalidImage as e:
        return {"status": "invalid", "error": str(e)}
    info = {
        "width": im.width,
        "height": im.height,
        "thumb": store.jpeg(im, 520),
        "preview": store.jpeg(im, 2200),
        "faces": [],
        "status": "manual",
        "error": reason if p["analysis"] else "",
    }
    if not provider or not p["analysis"]:
        return info
    try:
        detections = provider.detect(im)
    except Exception:  # noqa: BLE001 - retain usable previews on provider failure
        info.update(
            status="error",
            error="Ошибка анализа изображения. Доступна ручная разметка.",
        )
        return info
    info["status"] = "ready" if detections else "empty"
    if not detections:
        return info
    with transaction() as db:
        ar = db.get("SELECT revision FROM archives WHERE id=%s", p["archive_id"])
        rows = vectors(
            db,
            p["archive_id"],
            """f.group_id IN
            (SELECT id FROM clusters WHERE event_id=%s AND NOT locked AND NOT deferred) ORDER BY f.id""",
            p["event_id"],
        )
    info["revision"] = ar["revision"]
    index = GroupIndex(limits)
    index.load(rows)
    for d in detections:
        g = index.choose(p["id"], d.vector) if d.quality >= 0.35 else None
        if g:
            index.add(g, p["id"], d.vector)
        info["faces"].append((g, d, crop(im, d.box)))
    return info


def rankings(a, limits):
    if not limits.calibrated:
        return []
    with transaction() as db:
        refs = vectors(
            db,
            a,
            """f.id IN (SELECT face_id FROM exemplars) AND
                        f.employee_id IN (SELECT id FROM employees WHERE NOT archived)""",
        )
        if not refs:
            return []
        faces = vectors(db, a, "f.group_id IS NOT NULL")
        blocked = {}
        for row in db.all(
            "SELECT face_id,employee_id FROM rejections WHERE archive_id=%s", a
        ):
            blocked.setdefault(row["face_id"], set()).add(row["employee_id"])
    examples = [(r["employee_id"], r["v"]) for r in refs]
    out = []
    for f in faces:
        result = candidate(f["v"], examples, blocked.get(f["id"], set()), limits)
        if result:
            out.append((f["id"], *result))
    return out


def publish(db, j, info):
    a = j["archive_id"]
    ar = db.get("SELECT * FROM archives WHERE id=%s FOR UPDATE", a)
    if not db.one(
        "SELECT id FROM jobs WHERE id=%s AND token=%s AND available>clock_timestamp() FOR UPDATE",
        j["id"],
        j["token"],
    ):
        return False
    if j["kind"] == "suggest":
        if ar["analysis"] and j["generation"] == ar["revision"]:
            db.all("DELETE FROM suggestions WHERE archive_id=%s", a)
            for f, e, score in info:
                db.all(
                    "INSERT INTO suggestions VALUES(%s,%s,%s,%s,%s,%s)",
                    a,
                    f,
                    e,
                    ar["gallery"],
                    MODEL,
                    score,
                )
    else:
        p = db.one(
            "SELECT * FROM photos WHERE id=%s AND archive_id=%s AND generation=%s AND status='queued'",
            j["target"],
            a,
            j["generation"],
        )
        if p and info:
            if (
                info.get("revision", ar["revision"]) != ar["revision"]
                and ar["analysis"]
            ):
                db.all(
                    "UPDATE jobs SET token=NULL,attempts=attempts-1,available=now() WHERE id=%s",
                    j["id"],
                )
                return False
            if not ar["analysis"] and info["status"] in ["ready", "empty"]:
                garbage(db, *(key for _, _, key in info.get("faces", [])))
                info.update(status="manual", faces=[])
            garbage(db, p["thumb"], p["preview"])
            db.all(
                """UPDATE photos SET status=%s,error=%s,preview=%s,thumb=%s,width=%s,height=%s WHERE id=%s""",
                info["status"],
                info["error"],
                info.get("preview"),
                info.get("thumb"),
                info.get("width"),
                info.get("height"),
                p["id"],
            )
            for g, d, key in info.get("faces", []):
                if g:
                    db.all("UPDATE clusters SET version=version+1 WHERE id=%s", g)
                else:
                    g = new_group(db, a, p["event_id"])
                add_face(db, a, p["id"], g, d.box, key, d.quality, d.vector)
            if info.get("faces"):
                changed(db, a)
    db.all("DELETE FROM jobs WHERE id=%s", j["id"])
    return True


def execute(j, provider, reason, limits):
    a = j["archive_id"]
    if j["kind"] == "image":
        with transaction() as db:
            p = db.one(
                """SELECT p.*,a.analysis FROM photos p JOIN archives a ON a.id=p.archive_id
            WHERE p.id=%s AND p.archive_id=%s AND p.generation=%s""",
                j["target"],
                a,
                j["generation"],
            )
        result = analyze(p, provider, reason, limits) if p else None
    else:
        with transaction() as db:
            active = db.one(
                "SELECT 1 FROM archives WHERE id=%s AND revision=%s AND analysis",
                a,
                j["generation"],
            )
        result = rankings(a, limits) if active and provider else []
    with transaction() as db:
        published = publish(db, j, result)
        if not published and j["kind"] == "image" and result:
            garbage(
                db,
                result.get("thumb"),
                result.get("preview"),
                *(key for _, _, key in result.get("faces", [])),
            )
        return published


def initialize():
    try:
        provider = FaceRecognitionProvider()
    except MissingWeights as exc:
        return None, Policy(), str(exc)
    except Exception:  # noqa: BLE001 - native libraries may be missing
        return None, Policy(), "Не удалось загрузить OpenCV или модели"
    try:
        return provider, policy(), ""
    except (OSError, ValueError, TypeError, KeyError, OverflowError):
        return provider, Policy(), "Ошибка файла порогов. Именные подсказки отключены"


def run(once=False):
    provider, limits, reason = initialize()
    signal.signal(signal.SIGALRM, lambda *_: os._exit(124))
    next_maintenance = time.monotonic() + 3600
    while True:
        if not once and time.monotonic() >= next_maintenance:
            from .lifecycle import maintenance

            maintenance()
            next_maintenance = time.monotonic() + 3600
        purge()
        with transaction() as db:
            heartbeat(db, reason, limits)
            job = claim(db)
        if job:
            stop = threading.Event()
            th = threading.Thread(
                target=renew, args=(stop, job, reason, limits), daemon=True
            )
            th.start()
            signal.alarm(300)
            try:
                execute(job, provider, reason, limits)
            except Exception:  # noqa: BLE001 - job boundary, never log sensitive input
                print("Ошибка фонового задания", job["id"], flush=True)
                with transaction() as db:
                    db.all(
                        """UPDATE jobs SET token=NULL,available=clock_timestamp()+make_interval(secs=>%s)
                        WHERE id=%s AND token=%s""",
                        2 ** job["attempts"],
                        job["id"],
                        job["token"],
                    )
            finally:
                signal.alarm(0)
                stop.set()
                th.join()
        elif not once:
            time.sleep(2)
        if once:
            return
