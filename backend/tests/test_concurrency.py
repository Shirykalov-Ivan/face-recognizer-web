"""Use independent server connections for the two writers. Run only on fresh CI DBs."""

import os
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor

from archive import decisions, imports
from archive.db import Problem, access, transaction


@unittest.skipUnless(
    os.getenv("CONCURRENT_TESTS") == "1"
    and os.getenv("POSTGRES_DB", "").endswith("_test"),
    "Needs a separate multi-connection PostgreSQL database",
)
class ConcurrentEditors(unittest.TestCase):
    def test_only_one_wins(self):
        from django.contrib.auth import get_user_model

        users = [
            get_user_model().objects.create_user("writer" + str(i)).id for i in [1, 2]
        ]
        with transaction() as db:
            a = db.get(
                "INSERT INTO archives(title) VALUES('Параллельное редактирование') RETURNING id"
            )["id"]
            for u in users:
                db.all("INSERT INTO memberships VALUES(%s,%s,'editor',false)", a, u)
            event = db.get(
                "INSERT INTO events(archive_id,title,day) VALUES(%s,'Мероприятие',current_date) RETURNING id",
                a,
            )["id"]
            g = imports.new_group(db, a, event)
            ids = []
            for k in (1, 2):
                p = db.get(
                    "INSERT INTO photos(archive_id,event_id,original,digest) VALUES(%s,%s,%s,%s) RETURNING id",
                    a,
                    event,
                    "test-source-" + str(k),
                    str(k) * 64,
                )["id"]
                ids.append(
                    imports.add_face(
                        db, a, p, g, [0.1, 0.1, 0.3, 0.3], "test-crop-" + str(k)
                    )
                )
            employees = [
                db.get(
                    "INSERT INTO employees(archive_id,name,code,department) VALUES(%s,'Тест',%s,'') RETURNING id",
                    a,
                    str(i),
                )["id"]
                for i in range(2)
            ]
        start = threading.Barrier(2)

        def write(i):
            try:
                with transaction() as db:
                    start.wait(timeout=10)
                    access(db, a, users[i], "editor", True)
                    decisions.decide(
                        db,
                        a,
                        users[i],
                        g,
                        "assign",
                        {
                            "group_version": 1,
                            "face_ids": ids,
                            "employee_id": employees[i],
                        },
                        "writer-key-" + str(i),
                    )
                    return 200
            except Problem as ex:
                return ex.status

        with ThreadPoolExecutor(2) as pool:
            self.assertEqual(sorted(pool.map(write, [0, 1])), [200, 409])
        with transaction() as db:
            result = db.all("SELECT employee_id FROM faces WHERE archive_id=%s", a)
            self.assertEqual(len(result), 2)
            self.assertIn(result[0]["employee_id"], employees)
            self.assertEqual(result[0], result[1])
            self.assertEqual(
                db.get("SELECT count(*) n FROM history WHERE archive_id=%s", a)["n"], 1
            )
