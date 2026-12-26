"""One isolated scenario for a disposable database only."""

from io import BytesIO

import numpy as np
from archive import catalog as c
from archive import decisions as d
from archive import imports as imp
from archive import lifecycle as life
from archive import worker as w
from archive.db import Problem, access, transaction
from archive.recognition import Detection, Policy
from archive.storage import store
from PIL import Image


class FakeProvider:
    def detect(self, im):
        return [Detection([0.1, 0.1, 0.5, 0.5], 0.9, np.eye(128, dtype=np.float32)[0])]


def expect(status, fn):
    try:
        fn()
    except Problem as ex:
        assert ex.status == status, (ex.status, ex.detail)
    else:
        raise AssertionError("Expected conflict or access denial")


def run(u, reader):
    provider = FakeProvider()
    limits = Policy(calibrated=True)
    with transaction() as db:
        a = db.get(
            "INSERT INTO archives(title,analysis) VALUES('Основной',true) RETURNING id"
        )["id"]
        b = db.get("INSERT INTO archives(title) VALUES('Закрытый') RETURNING id")["id"]
        db.all(
            "INSERT INTO memberships VALUES(%s,%s,'manager',true),(%s,%s,'reader',false)",
            a,
            u,
            a,
            reader,
        )
        expect(404, lambda: access(db, b, u))
        expect(403, lambda: access(db, a, reader, "editor"))
        ev = db.get(
            "INSERT INTO events(archive_id,title,day) VALUES(%s,'Съёмка',current_date) RETURNING id",
            a,
        )["id"]
        batch = db.get(
            "INSERT INTO batches(archive_id,event_id) VALUES(%s,%s) RETURNING id", a, ev
        )["id"]
        for k in range(18):
            buf = BytesIO()
            Image.new("RGB", (90, 100), (k * 12, 32, 1)).save(buf, "PNG")
            imp.ingest(
                db,
                a,
                batch,
                "one",
                "import-key" + str(k),
                *store.save([buf.getvalue()]),
            )
        assert imp.ingest(
            db, a, batch, "one", "another-key", *store.save([buf.getvalue()])
        )["duplicate"]
        assert len(imp.batch_state(db, a, batch)["items"]) == 19
        assert len(c.photos(db, a, {})["results"]) == 18
        event2 = db.get(
            "INSERT INTO events(archive_id,title,day) VALUES(%s,'Ещё одна съёмка',current_date) RETURNING id",
            a,
        )["id"]
        batch2 = db.get(
            "INSERT INTO batches(archive_id,event_id) VALUES(%s,%s) RETURNING id",
            a,
            event2,
        )["id"]
        item = imp.ingest(
            db, a, batch2, "one", "second-event", *store.save([buf.getvalue()])
        )
        assert item["duplicate"]
        assert (
            imp.ingest(
                db, a, batch2, "one", "second-event", *store.save([buf.getvalue()])
            )
            == item
        )
        assert len(c.photos(db, a, {"event": str(event2)})["results"]) == 1
        assert len(c.photos(db, a, {})["results"]) == 18

    def drain():
        for _ in range(100):
            with transaction() as db:
                j = w.claim(db)
            if not j:
                return
            w.execute(j, provider, "", limits)
        raise AssertionError("Queue never drained")

    drain()
    with transaction() as db:
        groups = c.group_list(db, a, {"min": "2", "event": str(ev)})["results"]
        assert len(groups) == 1 and groups[0]["total"] == 18
        g = groups[0]["id"]
        detail = c.detail(db, a, g)
        assert not detail["candidate_id"]
        assert not c.employee_list(db, a, {}, False)["results"]
        e, s = [
            c.save_employee(db, a, u, {"name": "Иван", "code": v})["id"]
            for v in ["1", "2"]
        ]
        ids = [f["id"] for f in detail["faces"]]
        body = {
            "group_version": detail["version"],
            "face_ids": ids[:16],
            "employee_id": e,
        }
        result = d.decide(db, a, u, g, "assign", body, "first-choice")
        assert result == d.decide(db, a, u, g, "assign", body, "first-choice")
        expect(409, lambda: d.decide(db, a, u, g, "assign", body, "other-choice"))
        assert len(c.detail(db, a, g)["faces"]) == 2
        expect(
            409,
            lambda: d.decide(
                db, a, u, g, "assign", {**body, "employee_id": s}, "first-choice"
            ),
        )
        assert not c.group_list(db, a, {"event": str(event2)})["results"]
        assert len(c.photos(db, a, {}, e, True)["results"]) == 16
        p = detail["faces"][0]["photo_id"]
        imp.manual(db, a, u, p, {"box": [0.6, 0.6, 0.3, 0.3], "employee_id": s})
        assert c.photos(db, a, {}, s)["results"][0]["id"] == p
        assert len(c.photo_info(db, a, p, True, s)["faces"]) == 1
        assert len(c.photo_info(db, a, p, False, None)["faces"]) == 2
        expect(403, lambda: c.media(db, access(db, a, reader), "original", p))
        d.approve(db, a, u, e, ids[0], False)
    drain()
    with transaction() as db:
        w.heartbeat(db, "", limits)
        assert c.detail(db, a, g)["candidate_id"] == e
        w.heartbeat(db, "", Policy())
        assert c.detail(db, a, g)["candidate_id"] is None
        w.heartbeat(db, "", limits)
        db.all("UPDATE employees SET archived=true WHERE id=%s", e)
        d.approve(db, a, u, e, ids[0], True)
        assert not c.references(db, a, e)
        expect(404, lambda: d.approve(db, a, u, e, ids[0], False))
        db.all("UPDATE employees SET archived=false WHERE id=%s", e)
        d.approve(db, a, u, e, ids[0], False)
        d.undo(db, a, u, result["decision_id"])
        assert not c.references(db, a, e)
        assert len(c.detail(db, a, g)["faces"]) == 18
        split = d.decide(
            db,
            a,
            u,
            g,
            "split",
            {"group_version": c.detail(db, a, g)["version"], "face_ids": ids[:2]},
            "split-key",
        )
        assert len(c.group_list(db, a, {})["results"]) == 2
        d.undo(db, a, u, split["decision_id"])
        assert len(c.group_list(db, a, {})["results"]) == 1
        rejected = d.decide(
            db,
            a,
            u,
            g,
            "reject",
            {
                "group_version": c.detail(db, a, g)["version"],
                "face_ids": ids[16:],
                "employee_id": e,
            },
            "reject-pair",
        )
        assert len(db.all("SELECT * FROM rejections WHERE archive_id=%s", a)) == 2
        d.undo(db, a, u, rejected["decision_id"])
        assert not db.all("SELECT * FROM rejections WHERE archive_id=%s", a)
        wrong = d.decide(
            db,
            a,
            u,
            g,
            "assign",
            {
                "group_version": c.detail(db, a, g)["version"],
                "face_ids": [ids[0]],
                "employee_id": e,
            },
            "wrong-key",
        )
        d.approve(db, a, u, e, ids[0], False)
        current = db.get("SELECT version FROM faces WHERE id=%s", ids[0])
        removed = d.decide(
            db,
            a,
            u,
            None,
            "unassign",
            {"face_ids": [ids[0]], "employee_id": e, "version": current["version"]},
            "remove-key",
        )
        assert not c.references(db, a, e)
        d.undo(db, a, u, removed["decision_id"])
        assert c.references(db, a, e)
        expect(409, lambda: d.decide(db, a, u, g, "assign", body, "old-version"))
        assert wrong["count"] == 1
        buf = BytesIO()
        Image.new("RGB", (33, 33)).save(buf, "PNG")
        imp.ingest(db, a, batch, "late", "late-photo", *store.save([buf.getvalue()]))
        db.all(
            "UPDATE jobs SET available=now()-interval '10 seconds' WHERE kind='image'"
        )
        j = w.claim(db)
        assert j["kind"] == "image"
        db.all(
            "UPDATE jobs SET available=now()-interval '1 second' WHERE id=%s", j["id"]
        )
        other = w.claim(db)
        assert j["id"] == other["id"] and j["token"] != other["token"]
        assert not w.publish(db, j, {})
        life.delete(db, a, u, "photo", j["target"])
        assert not w.publish(db, other, {})
        life.delete(db, a, u, "photo", p)
        expect(404, lambda: c.media(db, access(db, a, u), "preview", p))
        life.delete(db, a, u, "employee", e)
    drain()
    life.purge()
