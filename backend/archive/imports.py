import json

from .db import key_of, number, require
from .recognition import MODEL
from .storage import crop, store


def enqueue(db, a, kind, target, generation):
    db.all(
        """INSERT INTO jobs(archive_id,kind,target,generation) VALUES(%s,%s,%s,%s)
           ON CONFLICT DO NOTHING""",
        a,
        kind,
        target,
        generation,
    )


def changed(db, a, examples=False):
    row = db.get(
        """UPDATE archives SET revision=revision+1,gallery=gallery+%s WHERE id=%s
               RETURNING revision,analysis""",
        int(examples),
        a,
    )
    if row["analysis"]:
        db.all(
            "DELETE FROM jobs WHERE archive_id=%s AND kind='suggest' AND token IS NULL",
            a,
        )
        enqueue(db, a, "suggest", a, row["revision"])


def garbage(db, *keys):
    for k in keys:
        if k:
            db.all("INSERT INTO garbage(key) VALUES(%s) ON CONFLICT DO NOTHING", k)


def ingest(db, a, batch, label, key, obj, digest):
    key_of(key)
    b = db.get("SELECT event_id FROM batches WHERE archive_id=%s AND id=%s", a, batch)
    item = db.one(
        "SELECT id,digest,duplicate FROM items WHERE batch_id=%s AND client_key=%s",
        batch,
        key,
    )
    if item:
        require(item.pop("digest") == digest, "Ключ уже использован для другого файла")
        garbage(db, obj)
        return item
    require(
        db.get("SELECT count(*) n FROM items WHERE batch_id=%s", batch)["n"] < 2000,
        "Не больше 2000 файлов в пакете",
        413,
    )
    p = db.one("SELECT id FROM photos WHERE archive_id=%s AND digest=%s", a, digest)
    duplicate = bool(p)
    if not p:
        p = db.get(
            """INSERT INTO photos(archive_id,event_id,original,digest) VALUES(%s,%s,%s,%s) RETURNING id""",
            a,
            b["event_id"],
            obj,
            digest,
        )
        enqueue(db, a, "image", p["id"], 1)
    else:
        garbage(db, obj)
    db.all(
        "INSERT INTO event_photos VALUES(%s,%s,%s) ON CONFLICT DO NOTHING",
        a,
        b["event_id"],
        p["id"],
    )
    return db.get(
        """INSERT INTO items(archive_id,batch_id,photo_id,label,duplicate,client_key,digest)
        VALUES(%s,%s,%s,%s,%s,%s,%s) RETURNING id,duplicate""",
        a,
        batch,
        p["id"],
        label[:250],
        duplicate,
        key,
        digest,
    )


def batch_state(db, a, b):
    row = db.get("SELECT id,event_id FROM batches WHERE archive_id=%s AND id=%s", a, b)
    row["items"] = db.all(
        """SELECT i.id,i.label,i.duplicate,p.id photo_id,coalesce(p.status,'deleted') status,
        p.error,p.preview IS NOT NULL ready, EXISTS(SELECT 1 FROM faces WHERE photo_id=p.id) has_faces FROM items i LEFT JOIN photos p ON i.photo_id=p.id
        WHERE i.archive_id=%s AND i.batch_id=%s ORDER BY i.id""",
        a,
        b,
    )
    return row


def retry(db, a, p):
    row = db.get("SELECT * FROM photos WHERE archive_id=%s AND id=%s", a, p)
    require(
        row["status"] in ["error", "manual", "invalid"]
        and not db.one("SELECT id FROM faces WHERE photo_id=%s", p),
        "У снимка уже есть разметка или обработка ещё идёт",
    )
    db.all("DELETE FROM jobs WHERE archive_id=%s AND target=%s AND kind='image'", a, p)
    db.all(
        "UPDATE photos SET status='queued',error='',generation=generation+1 WHERE id=%s",
        p,
    )
    enqueue(db, a, "image", p, row["generation"] + 1)


def new_group(db, a, e, locked=False):
    return db.get(
        "INSERT INTO clusters(archive_id,event_id,locked) VALUES(%s,%s,%s) RETURNING id",
        a,
        e,
        locked,
    )["id"]


def add_face(db, a, p, g, box, key, quality=1, vector=None):
    f = db.get(
        """INSERT INTO faces(archive_id,photo_id,group_id,box,crop,quality,manual)
                VALUES(%s,%s,%s,%s,%s,%s,%s) RETURNING id""",
        a,
        p,
        g,
        json.dumps(box),
        key,
        quality,
        vector is None,
    )["id"]
    if vector is not None:
        db.all(
            "INSERT INTO embeddings VALUES(%s,%s,%s,%s)",
            a,
            f,
            MODEL,
            json.dumps(vector.tolist()),
        )
    return f


def manual(db, a, u, p, data, request_key=None):
    from PIL import Image

    from .decisions import apply_decision, employee

    if request_key is not None:
        old, fingerprint = db.replay(a, u, request_key, [p, "manual", data])
        if old is not None:
            return old
    person = data.get("employee_id")
    if person is not None:
        employee(db, a, person)

    row = db.get(
        "SELECT * FROM photos WHERE archive_id=%s AND id=%s AND preview IS NOT NULL AND status!='queued'",
        a,
        p,
    )
    box = data.get("box")
    require(isinstance(box, list) and len(box) == 4, "Выделите лицо", 400)
    with Image.open(store.path(row["preview"])) as im:
        key = crop(im, box)
    g = new_group(db, a, row["event_id"], True)
    f = add_face(db, a, p, g, box, key)
    history_id = db.audit(a, u, "manual")
    if person is not None:
        apply_decision(
            db,
            a,
            u,
            g,
            "assign",
            {
                "group_version": 1,
                "employee_id": number(data["employee_id"]),
                "face_ids": [f],
            },
        )
    result = {"face_id": f, "group_id": g}
    if request_key is not None:
        db.remember(history_id, request_key, fingerprint, result)
    return result
