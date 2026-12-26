import json
import os
from datetime import timedelta
from pathlib import Path
from time import time

from .db import require, transaction
from .imports import changed, garbage
from .storage import store


def tombstone(a, kind, obj):
    log = Path(os.environ.get("DELETIONS", "private/deletions.jsonl"))
    log.parent.mkdir(exist_ok=True, parents=True)
    with log.open("a") as out:
        out.write(json.dumps([a, kind, obj]) + "\n")
        out.flush()
        os.fsync(out.fileno())


def forget_faces(db, a, where, params):
    faces = db.all(
        "SELECT id,crop,group_id FROM faces WHERE archive_id=%s AND " + where,
        a,
        *params,
    )
    if not faces:
        return
    garbage(db, *(f["crop"] for f in faces))
    db.all(
        "UPDATE clusters SET version=version+1 WHERE id=ANY(%s)",
        list({f["group_id"] for f in faces if f["group_id"]}),
    )
    db.all("DELETE FROM faces WHERE id=ANY(%s)", [f["id"] for f in faces])
    changed(db, a, True)


def delete(db, a, u, kind, i, replay=False):
    if kind == "photo":
        p = db.one("SELECT * FROM photos WHERE archive_id=%s AND id=%s", a, i)
        if not p and replay:
            return
        require(p, "Снимок не найден", 404)
        if not replay:
            tombstone(a, kind, i)
        db.all(
            "DELETE FROM jobs WHERE archive_id=%s AND kind='image' AND target=%s", a, i
        )
        db.all("UPDATE items SET label='Удалено',digest='' WHERE photo_id=%s", i)
        garbage(db, p["original"], p["thumb"], p["preview"])
        forget_faces(db, a, "photo_id=%s", [i])
        db.all("DELETE FROM photos WHERE id=%s", i)
    elif kind == "employee":
        e = db.one("SELECT id FROM employees WHERE archive_id=%s AND id=%s", a, i)
        if not e and replay:
            return
        require(e, "Сотрудник не найден", 404)
        if not replay:
            tombstone(a, kind, i)
        forget_faces(db, a, "employee_id=%s", [i])
        db.all("DELETE FROM employees WHERE id=%s", i)
    elif kind == "face":
        if replay and not db.one(
            "SELECT 1 FROM faces WHERE archive_id=%s AND id=%s", a, i
        ):
            return
        if not replay:
            tombstone(a, kind, i)
        forget_faces(db, a, "id=%s", [i])
    else:
        raise ValueError("kind")
    db.audit(a, u, "delete_" + kind)


def purge(limit=100):
    with transaction() as db:
        keys = db.all("SELECT key FROM garbage LIMIT %s FOR UPDATE SKIP LOCKED", limit)
        for k in keys:
            store.delete(k["key"])
            db.all("DELETE FROM garbage WHERE key=%s", k["key"])
    return len(keys)


def maintenance():
    with transaction() as db:
        if not db.get("SELECT pg_try_advisory_xact_lock(51840012) AS acquired")[
            "acquired"
        ]:
            return
        for ar in db.all("SELECT * FROM archives ORDER BY id FOR UPDATE"):
            a = ar["id"]
            if ar["audit_days"]:
                db.all(
                    "DELETE FROM history WHERE archive_id=%s AND created<now()-%s",
                    a,
                    timedelta(days=ar["audit_days"]),
                )
            if ar["unknown_days"]:
                for row in db.all(
                    "SELECT id FROM faces WHERE archive_id=%s AND employee_id IS NULL AND created<now()-%s LIMIT 500",
                    a,
                    timedelta(days=ar["unknown_days"]),
                ):
                    delete(db, a, 0, "face", row["id"])
            # With no expiry psycopg sends an untyped NULL. Explicit intervals
            # keep both cutoffs timestamps and leave the general cutoff disabled.
            for row in db.all(
                """SELECT id FROM photos WHERE archive_id=%s AND
                ((status='invalid' AND created < now() - %s::interval)
                 OR created < now() - %s::interval) LIMIT 500""",
                a,
                timedelta(days=ar["quarantine_days"]),
                timedelta(days=ar["photo_days"]) if ar["photo_days"] else None,
            ):
                delete(db, a, 0, "photo", row["id"])
    cutoff = time() - 86400
    with transaction() as db:
        live = {
            x["key"]
            for x in db.all("""SELECT original AS key FROM photos UNION SELECT preview FROM photos
            UNION SELECT thumb FROM photos UNION SELECT crop FROM faces""")
        }
    for path in store.root.glob("??/" + "?" * 32):
        if path.name not in live and path.exists() and path.stat().st_mtime < cutoff:
            store.delete(path.name)
    while purge():
        pass
