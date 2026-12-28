import json
import os
import unittest
from contextlib import closing
from io import BytesIO, StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from PIL import Image

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
os.environ.setdefault("SECRET_KEY", "unit-tests-only")
import django
from archive import worker
from archive.db import transaction
from archive.recognition import Policy
from archive.storage import store
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import CommandError, call_command
from django.test import Client

from tests.scenario import FakeProvider, run

django.setup()


class PublicTests(unittest.TestCase):
    def test_denials(self):
        c = Client(enforce_csrf_checks=True)
        self.assertIn("csrf", c.get("/api/v1/session").json())
        self.assertEqual(
            c.post("/api/v1/session", {"username": "check"}).status_code, 403
        )
        for path in (
            "archives",
            "storage",
            "archives/1/groups",
            "archives/3/photos/1/preview",
            "archives/1/status",
        ):
            self.assertEqual(c.get("/api/v1/" + path).status_code, 403)
        self.assertGreaterEqual(len(c.get("/api/v1/openapi.json").json()["paths"]), 30)


@unittest.skipUnless(
    os.environ.get("INTEGRATION") == "1"
    and os.environ.get("POSTGRES_DB", "").endswith("_test"),
    "Requires dedicated test database",
)
class Integration(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.old = store.root
        store.root = Path(self.temp.name)
        self.enterContext(
            patch.dict(os.environ, {"DELETIONS": str(store.root / "erase")})
        )
        self.password = "example-test-user-8233"
        self.user = get_user_model().objects.create_superuser(
            "admin" + self._testMethodName, password=self.password
        )
        self.reader = get_user_model().objects.create_user(
            "reader" + self._testMethodName, password=self.password
        )

    def tearDown(self):
        store.root = self.old
        self.temp.cleanup()

    def test_flow(self):
        run(self.user.id, self.reader.id)

    def test_cleanup_retention_and_replay(self):
        with transaction() as db:
            a = db.get(
                "INSERT INTO archives(title) VALUES('Срок хранения') RETURNING id"
            )["id"]
            event = db.get(
                "INSERT INTO events(archive_id,title,day) VALUES(%s,'Съёмка',current_date) RETURNING id",
                a,
            )["id"]

            def insert(status, days):
                key, digest = store.save([f"{status}-{days}".encode()])
                photo = db.get(
                    """INSERT INTO photos(archive_id,event_id,original,digest,status,created)
                    VALUES(%s,%s,%s,%s,%s,now()-make_interval(days=>%s)) RETURNING id""",
                    a,
                    event,
                    key,
                    digest,
                    status,
                    days,
                )
                return photo["id"], key

            old = insert("manual", 365)
            expired = insert("invalid", 8)
            recent = insert("invalid", 1)

        def check_remaining(*entries):
            with transaction() as db:
                rows = db.all("SELECT id FROM photos WHERE archive_id=%s", a)
            self.assertCountEqual([row["id"] for row in rows], [i for i, _ in entries])
            for entry in (old, expired, recent):
                self.assertEqual(store.path(entry[1]).exists(), entry in entries)

        call_command("cleanup")
        check_remaining(old, recent)
        with transaction() as db:
            db.all("UPDATE archives SET photo_days=30 WHERE id=%s", a)
        call_command("cleanup")
        check_remaining(recent)

        journal = store.root / "replay.jsonl"
        journal.write_text(json.dumps([a, "photo", recent[0]]) + "\n")
        for _ in range(2):
            call_command("cleanup", replay=str(journal))
            check_remaining()
        with transaction() as db:
            row = db.get(
                "SELECT count(*) n FROM history WHERE archive_id=%s AND action='delete_photo'",
                a,
            )
        self.assertEqual(row["n"], 3)

    def test_bootstrap(self):
        old_hash = self.user.password
        with patch.dict(os.environ, {"ACCOUNT_PASSWORD": "short"}):
            output = StringIO()
            call_command(
                "create_account", "bootstrap", "--admin", "--if-no-admin", stdout=output
            )
            self.assertIn("уже создан", output.getvalue())
            self.user.refresh_from_db()
            self.assertEqual(self.user.password, old_hash)
            with self.assertRaises(CommandError):
                call_command("create_account", "bootstrap", stdout=output)
            self.assertFalse(
                get_user_model().objects.filter(username="bootstrap").exists()
            )

    def test_password_change(self):
        session = "/api/v1/session"
        change = session + "/password"
        current = Client(enforce_csrf_checks=True)
        other = Client()
        self.assertEqual(other.post(change, {}).status_code, 403)
        for client in (current, other):
            client.force_login(self.user)
        fresh = "unique-test-pass-934830"
        data = {
            "old_password": self.password,
            "new_password1": fresh,
            "new_password2": fresh,
        }
        self.assertEqual(current.post(change, data).status_code, 403)
        current.defaults.update(HTTP_X_CSRFTOKEN=current.get(session).json()["csrf"])
        for invalid in (
            {"old_password": "wrong"},
            {"new_password2": "typo"},
            {"new_password1": "0123", "new_password2": "0123"},
            {"new_password1": self.password, "new_password2": self.password},
        ):
            self.assertEqual(
                current.post(
                    change, data | invalid, content_type="application/json"
                ).status_code,
                400,
            )
        self.assertEqual(
            current.post(change, data, content_type="application/json").status_code, 200
        )
        self.assertEqual(current.get(session).json()["username"], self.user.username)
        self.assertIsNone(other.get(session).json()["username"])
        self.assertFalse(
            other.login(username=self.user.username, password=self.password)
        )
        self.assertTrue(other.login(username=self.user.username, password=fresh))

    def test_http(self):
        c = Client(enforce_csrf_checks=True)
        session = "/api/v1/session"
        token = c.get(session).json()["csrf"]
        r = c.post(
            session,
            {"username": self.user.username, "password": self.password},
            HTTP_X_CSRFTOKEN=token,
        )
        self.assertEqual(r.status_code, 200)
        c.defaults.update(HTTP_X_CSRFTOKEN=r.json()["csrf"])

        def post(url, body):
            r = c.post(url, body, content_type="application/json")
            self.assertIn(r.status_code, [200, 201], r.content[:200])
            return r.json()

        base = "/api/v1/archives"
        a = post(base, {"title": "Съёмки"})["id"]
        base += "/" + str(a)
        for path in (
            "status",
            "history",
            "members",
            "events",
            "photos",
            "groups",
            "employees",
            "settings",
            "imports",
        ):
            self.assertEqual(c.get(base + "/" + path).status_code, 200, path)
        ev = post(base + "/events", {"title": "Открытие", "day": "2026-01-02"})["id"]
        b = post(base + f"/events/{ev}/imports", {})["id"]
        buf = BytesIO()
        Image.new("RGB", (140, 200)).save(buf, "JPEG")
        r = c.post(
            base + f"/imports/{b}/items",
            {"file": SimpleUploadedFile("a.jpg", buf.getvalue())},
            HTTP_IDEMPOTENCY_KEY="multipart-test",
        )
        self.assertEqual(r.status_code, 200, r.content[:200])
        with transaction() as db:
            j = worker.claim(db)
        worker.execute(j, FakeProvider(), "", Policy())
        item = c.get(base + f"/imports/{b}").json()["items"][0]
        self.assertEqual(item["status"], "manual")
        p = base + "/photos/" + str(item["photo_id"])
        e = post(base + "/employees", {"name": "Ирина", "code": "TEST"})["id"]
        box = {"box": [0.1, 0.1, 0.3, 0.3], "employee_id": e}

        def submit(payload):
            return c.post(
                p + "/manual",
                payload,
                content_type="application/json",
                HTTP_IDEMPOTENCY_KEY="manual-http",
            )

        before = set(store.root.glob("??/*"))
        self.assertEqual(submit(box | {"employee_id": 9999999}).status_code, 404)
        self.assertEqual(set(store.root.glob("??/*")), before)
        first = submit(box)
        self.assertEqual(first.status_code, 200)
        self.assertEqual(first.json(), submit(box).json())
        self.assertEqual(submit(box | {"box": [0, 0, 0.2, 0.3]}).status_code, 409)
        self.assertEqual(len(set(store.root.glob("??/*")) - before), 1)
        self.assertEqual(len(c.get(p).json()["faces"]), 1)
        self.assertEqual(
            c.post(
                base + "/groups/1/decisions",
                {"action": "unassign"},
                content_type="application/json",
            ).status_code,
            400,
        )
        before = set(store.root.glob("??/*"))
        self.assertEqual(
            c.post(
                base + f"/imports/{b}/items",
                {"file": SimpleUploadedFile("b.jpg", b"other-file")},
                HTTP_IDEMPOTENCY_KEY="multipart-test",
            ).status_code,
            409,
        )
        self.assertEqual(set(store.root.glob("??/*")), before)
        self.assertEqual(
            len(c.get(base + f"/employees/{e}/photos").json()["results"]), 1
        )
        with closing(c.get(p + "/preview")) as preview:
            self.assertEqual(preview.status_code, 200)
            self.assertTrue(b"".join(preview.streaming_content).startswith(b"\xff\xd8"))
        self.assertEqual(c.get(p + "/original").status_code, 403)
        outsider = Client()
        outsider.force_login(self.reader)
        for path in (p + "/thumb", base + "/status", base + "/groups"):
            self.assertEqual(outsider.get(path).status_code, 404)
        post(base + "/members", {"username": self.reader.username, "role": "reader"})
        with closing(outsider.get(p + "/preview")) as preview:
            self.assertEqual(preview.status_code, 200)
        self.assertEqual(outsider.get(base + "/groups").status_code, 403)
        self.assertEqual(outsider.get(p + "/original").status_code, 403)
        post(
            base + "/members",
            {"username": self.reader.username, "role": "reader", "original": True},
        )
        with closing(outsider.get(p + "/original")) as download:
            self.assertEqual(download.status_code, 200)
            self.assertEqual(b"".join(download.streaming_content), buf.getvalue())
        post(base + "/members", {"username": self.reader.username, "role": "remove"})
        self.assertEqual(outsider.get(p + "/preview").status_code, 404)
        self.assertEqual(c.delete(p).status_code, 200)
        self.assertEqual(outsider.get(p + "/thumb").status_code, 404)

    def test_expired_job_cannot_publish(self):
        with transaction() as db:
            a = db.get(
                "INSERT INTO archives(title) VALUES('Истёкшее задание') RETURNING id"
            )["id"]
            job = db.get(
                """INSERT INTO jobs(archive_id,kind,target,generation,token,available)
              VALUES(%s,'suggest',%s,1,gen_random_uuid(),now()+interval '1 millisecond') RETURNING *""",
                a,
                a,
            )
            db.all("SELECT pg_sleep(0.02)")
            self.assertFalse(worker.publish(db, job, []))
            db.get("DELETE FROM jobs WHERE id=%s RETURNING id", job["id"])
