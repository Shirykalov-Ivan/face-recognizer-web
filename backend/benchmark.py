"""Reproducible service timings on synthetic data in a disposable database."""

import json
import os
import resource
import statistics
import time
from io import BytesIO

from archive import catalog as c
from archive import decisions as d
from archive import imports as imp
from archive import worker as w
from archive.db import access, transaction
from archive.recognition import Policy
from archive.storage import store
from PIL import Image
from tests.scenario import FakeProvider


def run(u, count=100):
    if not os.environ.get("POSTGRES_DB", "").endswith("_test"):
        raise RuntimeError("Только для изолированной тестовой БД с суффиксом _test")
    with transaction() as db:
        a = db.get(
            "INSERT INTO archives(title,analysis) VALUES('Замер',true) RETURNING id"
        )["id"]
        db.all("INSERT INTO memberships VALUES(%s,%s,'manager',false)", a, u)
        e = db.get(
            "INSERT INTO events(archive_id,title,day) VALUES(%s,'Замер',current_date) RETURNING id",
            a,
        )["id"]
        b = db.get(
            "INSERT INTO batches(archive_id,event_id) VALUES(%s,%s) RETURNING id", a, e
        )["id"]
        employee = c.save_employee(db, a, u, {"name": "Тест", "code": "000"})["id"]
    start = time.monotonic()
    for i in range(count):
        buf = BytesIO()
        Image.new("RGB", (800, 600), (i % 256, i // 256, 0)).save(buf, "PNG")
        obj = store.save([buf.getvalue()])
        with transaction() as db:
            access(db, a, u, "editor", True)
            imp.ingest(db, a, b, "synthetic.png", f"measure-{i}", *obj)
    uploaded = time.monotonic()
    while True:
        with transaction() as db:
            job = w.claim(db)
        if not job:
            break
        if job["archive_id"] != a:
            raise RuntimeError("Нужна пустая очередь заданий")
        w.execute(job, FakeProvider(), "", Policy())
    analyzed = time.monotonic()
    with transaction() as db:
        access(db, a, u, "editor", True)
        g = c.group_list(db, a, {})["results"][0]
        ids = [f["id"] for f in c.detail(db, a, g["id"])["faces"]]
        assert len(ids) == count
        d.decide(
            db,
            a,
            u,
            g["id"],
            "assign",
            {"group_version": g["version"], "face_ids": ids, "employee_id": employee},
            "measure-assign",
        )
    signed = time.monotonic()
    queries = []
    for _ in range(50):
        t = time.monotonic()
        with transaction() as db:
            access(db, a, u)
            assert len(c.photos(db, a, {}, employee, True)["results"]) == min(40, count)
        queries.append(1000 * (time.monotonic() - t))
    print(
        json.dumps(
            {
                "synthetic_photos": count,
                "synthetic_resolution": "800x600",
                "fake_provider": True,
                "import_seconds": round(uploaded - start, 3),
                "images_per_minute": round(count * 60 / (uploaded - start), 1),
                "worker_seconds": round(analyzed - uploaded, 3),
                "one_assignment_seconds": round(signed - analyzed, 3),
                "pages": len(queries),
                "page_size": 40,
                "collection_p95_ms": round(statistics.quantiles(queries, n=100)[94], 3),
                "max_rss_kib": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    with transaction() as db:
        u = db.get("SELECT id FROM auth_user LIMIT 1")["id"]
    run(u)
