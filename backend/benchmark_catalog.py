"""Measure catalog queries on generated metadata inside a rolled-back test transaction."""

import json
import os
import statistics
import time

from archive import catalog
from archive.db import transaction


def populate(db):
    a = db.get(
        "INSERT INTO archives(title) VALUES('Нагрузочная проверка') RETURNING id"
    )["id"]
    db.all(
        """INSERT INTO events(archive_id,title,day)
            SELECT %s,'Event '||i,current_date-i FROM generate_series(1,100) i""",
        a,
    )
    db.all(
        """INSERT INTO employees(archive_id,name,code,department)
            SELECT %s, 'Card '||i,i::text,'Test' FROM generate_series(1,1000) i""",
        a,
    )
    db.all(
        """WITH e AS (SELECT id,row_number() OVER(ORDER BY id) num FROM events WHERE archive_id=%s)
            INSERT INTO photos(archive_id,event_id,original,digest,status,preview)
            SELECT %s,e.id,concat('test-', %s::text, '-',i),lpad(i::text,64,'0'),'ready','prev'||i
            FROM generate_series(1,50000) i JOIN e ON e.num=1+(i-1)/500 ORDER BY i""",
        a,
        a,
        a,
    )
    db.all(
        "INSERT INTO event_photos SELECT archive_id,event_id,id FROM photos WHERE archive_id=%s",
        a,
    )
    db.all(
        """WITH p AS (SELECT id,row_number() OVER(ORDER BY id) num FROM photos WHERE archive_id=%s)
            INSERT INTO faces(archive_id,photo_id,employee_id,box,crop,quality,manual)
            SELECT %s,p.id,s.id,'[0,0,0.2,0.2]','crop'||p.id,0.9,true
            FROM p JOIN employees s ON s.archive_id=%s AND s.code=(1+mod(p.num-1,1000))::text""",
        a,
        a,
        a,
    )
    return a


def measure(db, archive):
    events = db.all("SELECT id FROM events WHERE archive_id=%s ORDER BY id", archive)
    cards = db.all("SELECT id FROM employees WHERE archive_id=%s ORDER BY id", archive)
    assert len(cards) == 1000 and len(events) == 100
    cases = {
        "gallery": lambda i: catalog.photos(db, archive, {}, cards[i]["id"], True),
        "employees": lambda i: catalog.employee_list(db, archive, {}, True),
        "event": lambda i: catalog.photos(db, archive, {"event": str(events[i]["id"])}),
    }
    results = {}
    for name, query in cases.items():
        durations = []
        for i in range(22):
            start = time.perf_counter()
            result = query(i)
            durations.append((time.perf_counter() - start) * 1000)
            assert len(result["results"]) == 40 and result["next"]
        times = durations[2:]
        results[name] = {
            "median": round(statistics.median(times), 2),
            "p95": round(sorted(times)[18], 2),
        }
    return results


if __name__ == "__main__":
    if not os.getenv("POSTGRES_DB", "").endswith("_test"):
        raise RuntimeError("Только для изолированной тестовой БД с суффиксом _test")
    with transaction() as db, db.conn.transaction(force_rollback=True):
        archive = populate(db)
        for table in ("photos", "faces", "employees", "event_photos", "events"):
            db.all(f"ANALYZE {table}")
        print(
            json.dumps(
                {
                    "photos": 50000,
                    "employees": 1000,
                    "events": 100,
                    "page_size": 40,
                    "reads_per_case": 20,
                    "ms": measure(db, archive),
                },
                indent=2,
            )
        )
