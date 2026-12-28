import os
from shutil import disk_usage

import psycopg
from django.contrib.auth import authenticate, login, logout, update_session_auth_hash
from django.contrib.auth.forms import PasswordChangeForm
from django.http import FileResponse
from django.middleware.csrf import get_token
from django.utils.decorators import method_decorator
from django.views.decorators.csrf import csrf_protect
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

from . import catalog as c
from . import decisions as dec
from . import imports as imp
from . import lifecycle
from .db import Problem, access, field, key_of, number, page, require, transaction
from .storage import store


class Base(APIView):
    def handle_exception(self, exc):
        if isinstance(exc, Problem):
            return Response({"detail": exc.detail}, status=exc.status)
        if isinstance(exc, psycopg.IntegrityError):
            return Response(
                {"detail": "Запись уже существует или была изменена"}, status=409
            )
        return super().handle_exception(exc)

    def finalize_response(self, *args, **kwargs):
        response = super().finalize_response(*args, **kwargs)
        response["Cache-Control"] = "private, no-store"
        return response


@method_decorator(csrf_protect, name="dispatch")
class Session(Base):
    permission_classes = (AllowAny,)
    throttle_classes = (ScopedRateThrottle,)

    def get_throttles(self):
        if self.request.method == "POST":
            self.throttle_scope = "login"
        return super().get_throttles()

    def get(self, r):
        return Response(
            {
                "csrf": get_token(r),
                "username": r.user.get_username() if r.user.is_authenticated else None,
                "admin": r.user.is_superuser,
            }
        )

    def post(self, r):
        require(
            isinstance(r.data, dict) and isinstance(r.data.get("password"), str),
            "Проверьте логин и пароль",
            400,
        )
        user = authenticate(
            request=r,
            username=field(r.data, "username"),
            password=r.data.get("password", ""),
        )
        require(user, "Неверный логин или пароль", 403)
        login(r, user)
        return self.get(r)

    def delete(self, r):
        logout(r)
        return self.get(r)


class PasswordChange(Base):
    throttle_classes = (ScopedRateThrottle,)
    throttle_scope = "password"

    def post(self, r):
        fields = ("old_password", "new_password1", "new_password2")
        require(
            isinstance(r.data, dict)
            and all(
                isinstance(r.data.get(k), str) and 0 < len(r.data[k]) <= 4096
                for k in fields
            ),
            "Заполните все поля пароля",
            400,
        )
        form = PasswordChangeForm(r.user, r.data)
        if not form.is_valid():
            raise Problem(400, next(iter(form.errors.values()))[0])
        require(
            r.data["old_password"] != r.data["new_password1"],
            "Новый пароль совпадает с текущим",
            400,
        )
        user = form.save()
        update_session_auth_hash(r, user)
        return Response({"ok": True, "csrf": get_token(r)})


class StorageStatus(Base):
    def get(self, r):
        require(r.user.is_superuser, "Только администратор", 403)
        try:
            usage = disk_usage(store.root)
        except OSError:
            raise Problem(503, "Не удалось получить сведения о диске хранилища")
        return Response(
            {
                "total_bytes": usage.total,
                "used_bytes": usage.used,
                "free_bytes": usage.free,
                "mount": "bind" if os.getenv("MEDIA_BIND", "1") else "volume",
            }
        )


class Archives(Base):
    def get(self, r):
        with transaction() as db:
            return Response(
                db.all(
                    """SELECT a.id,a.title,m.role,m.original,a.analysis FROM archives a JOIN memberships m
                ON a.id=m.archive_id WHERE m.user_id=%s ORDER BY a.id""",
                    r.user.id,
                )
            )

    def post(self, r):
        require(r.user.is_superuser, "Только администратор", 403)
        require(isinstance(r.data, dict), "Ожидается объект", 400)
        with transaction() as db:
            a = db.get(
                "INSERT INTO archives(title) VALUES(%s) RETURNING id",
                field(r.data, "title"),
            )
            db.all(
                "INSERT INTO memberships VALUES(%s,%s,'manager',false)",
                a["id"],
                r.user.id,
            )
            db.audit(a["id"], r.user.id, "archive")
            return Response(a, status=201)


def read(db, m, op, i, q):
    a = m["id"]
    reader = m["role"] == "reader"
    if op == "events":
        sql = "SELECT id,title,day FROM events e WHERE archive_id=%s"
        if reader:
            sql += """ AND EXISTS(SELECT 1 FROM event_photos ep JOIN faces f ON f.photo_id=ep.photo_id
                          JOIN employees s ON s.id=f.employee_id WHERE ep.event_id=e.id AND NOT s.archived)"""
        return page(db, sql, [a], q.get("cursor"), 100)
    if op == "employees":
        return c.employee_list(db, a, q, reader)
    if op == "collection":
        return c.photos(db, a, q, i, reader)
    if op == "photo":
        return c.photo_info(db, a, i, reader, q.get("employee"))
    if op in ["preview", "original", "thumb", "crop"]:
        key = c.media(db, m, op, i)
        try:
            f = store.path(key).open("rb")
        except FileNotFoundError:
            raise Problem(404, "Файл недоступен")
        original = op == "original"
        extension = ".jpg"
        if original:
            header = f.read(12)
            f.seek(0)
            if header.startswith(b"\x89PNG"):
                extension = ".png"
            elif header[8:12] == b"WEBP":
                extension = ".webp"
        return FileResponse(
            f,
            as_attachment=original,
            filename="photo-" + str(i) + extension if original else "preview.jpg",
            content_type="application/octet-stream" if original else "image/jpeg",
        )
    if op == "photos":
        return c.photos(db, a, q)
    if op == "status":
        worker = db.one(
            "SELECT reason,calibrated FROM workers WHERE seen>now()-interval '100 seconds' ORDER BY seen DESC LIMIT 1"
        )
        return dict(
            worker=worker,
            **db.get(
                """SELECT count(*) FILTER(WHERE NOT failed) pending,count(*) FILTER(WHERE failed) failed,
           extract(epoch FROM now()-min(created) FILTER(WHERE NOT failed)) age FROM jobs WHERE archive_id=%s""",
                a,
            ),
        )
    if op == "batch":
        return imp.batch_state(db, a, i)
    if op == "batches":
        return page(
            db,
            "SELECT id,event_id,created FROM batches WHERE archive_id=%s",
            [a],
            q.get("cursor"),
        )
    if op == "groups":
        return c.group_list(db, a, q)
    if op == "group":
        return c.detail(db, a, i)
    if op == "references":
        return c.references(db, a, i)
    if op == "history":
        return page(
            db,
            """SELECT h.id,h.action,h.created,h.undone,h.snapshot IS NOT NULL AND NOT h.undone can_undo,
            coalesce(u.username,'Система') actor, (SELECT name FROM employees WHERE archive_id=h.archive_id AND id=(h.snapshot->>'employee_id')::bigint) employee, jsonb_array_length(h.snapshot->'faces') total
            FROM history h LEFT JOIN auth_user u ON u.id=h.actor WHERE h.archive_id=%s""",
            [a],
            q.get("cursor"),
        )
    if op == "settings":
        return m
    if op == "members":
        return db.all(
            """SELECT u.username,m.role,m.original FROM memberships m JOIN auth_user u ON m.user_id=u.id
        WHERE archive_id=%s ORDER BY u.username""",
            a,
        )
    raise Problem(405, "Метод не поддерживается")


def write(db, a, u, op, i, d, key, method, obj):
    if op == "events":
        db.audit(a, u, "event")
        return db.get(
            "INSERT INTO events(archive_id,title,day) VALUES(%s,%s,%s) RETURNING id",
            a,
            field(d, "title"),
            c.when(d.get("day")),
        )
    if op == "new_batch":
        db.audit(a, u, "import")
        db.get("SELECT id FROM events WHERE archive_id=%s AND id=%s", a, i)
        return db.get(
            "INSERT INTO batches(archive_id,event_id) VALUES(%s,%s) RETURNING id", a, i
        )
    if op == "items":
        return imp.ingest(db, a, i, d["file"].name, key, *obj)
    if op == "retry":
        db.audit(a, u, "retry")
        imp.retry(db, a, i)
    elif op == "manual":
        return imp.manual(db, a, u, i, d, key)
    elif op in ["employees", "employee"] and method == "POST":
        return c.save_employee(db, a, u, d, i)
    elif op == "references":
        dec.approve(db, a, u, i, number(d.get("face_id")), method == "DELETE")
    elif op in ("decisions", "split", "merge", "unassign"):
        if op == "decisions":
            require(
                d.get("action") in ("assign", "ignore", "reject", "defer", "resume"),
                "Неизвестная операция",
                400,
            )
        return dec.decide(
            db, a, u, i, d.get("action") if op == "decisions" else op, d, key
        )
    elif op == "undo":
        return dec.undo(db, a, u, i)
    elif op == "members":
        c.member(db, a, u, d)
    elif op == "settings":
        c.settings(db, a, u, d)
    elif op == "detach":
        db.get(
            "DELETE FROM event_photos WHERE archive_id=%s AND photo_id=%s AND event_id=%s RETURNING photo_id",
            a,
            i,
            number(d.get("event_id")),
        )
        db.audit(a, u, "detach")
    elif op in ("photo", "employee") and method == "DELETE":
        lifecycle.delete(db, a, u, op, i)
    else:
        raise Problem(405, "Метод не поддерживается")
    return {"ok": True}


# Route, operation, allowed methods and minimum roles (ordered as methods).
ROUTES = [
    ("events", "events", "GET POST", "reader editor"),
    ("events/<int:i>/imports", "new_batch", "POST", "editor"),
    ("imports", "batches", "GET", "editor"),
    ("imports/<int:i>", "batch", "GET", "editor"),
    ("imports/<int:i>/items", "items", "POST", "editor"),
    ("status", "status", "GET", "editor"),
    ("photos", "photos", "GET", "editor"),
    ("photos/<int:i>", "photo", "GET DELETE", "reader manager"),
    ("photos/<int:i>/manual", "manual", "POST", "editor"),
    ("photos/<int:i>/retry", "retry", "POST", "editor"),
    ("photos/<int:i>/detach", "detach", "POST", "editor"),
    ("photos/<int:i>/preview", "preview", "GET", "reader"),
    ("photos/<int:i>/thumb", "thumb", "GET", "reader"),
    ("photos/<int:i>/original", "original", "GET", "reader"),
    ("faces/<int:i>/crop", "crop", "GET", "editor"),
    ("groups", "groups", "GET", "editor"),
    ("groups/<int:i>", "group", "GET", "editor"),
    ("groups/<int:i>/split", "split", "POST", "editor"),
    ("groups/<int:i>/merge", "merge", "POST", "editor"),
    ("groups/<int:i>/decisions", "decisions", "POST", "editor"),
    ("unassign", "unassign", "POST", "editor"),
    ("decisions/<int:i>/undo", "undo", "POST", "editor"),
    ("history", "history", "GET", "editor"),
    ("employees", "employees", "GET POST", "reader editor"),
    ("employees/<int:i>", "employee", "POST DELETE", "editor manager"),
    (
        "employees/<int:i>/references",
        "references",
        "GET POST DELETE",
        "editor editor editor",
    ),
    ("employees/<int:i>/photos", "collection", "GET", "reader"),
    ("settings", "settings", "GET POST", "manager manager"),
    ("members", "members", "GET POST", "manager manager"),
]


class Endpoint(Base):
    operation = ""
    roles = None

    def request_api(self, r, a, i=None):
        require(r.method in self.roles, "Метод не поддерживается", 405)
        op = self.operation
        role = self.roles[r.method]
        u = r.user.id
        a = number(a)
        if i is not None:
            i = number(i)
        obj = None
        if op == "items":
            with transaction() as db:
                access(db, a, u, role)
                key_of(r.headers.get("Idempotency-Key"))
                db.get("SELECT id FROM batches WHERE archive_id=%s AND id=%s", a, i)
            f = r.FILES.get("file")
            require(f, "Добавьте файл", 400)
            obj = store.save(f.chunks())
        try:
            return self.dispatch_archive(r, a, i, u, op, role, obj)
        except (Problem, psycopg.IntegrityError):
            if obj:
                store.delete(obj[0])
            raise

    def dispatch_archive(self, r, a, i, u, op, role, obj):
        with transaction() as db:
            m = access(db, a, u, role, r.method != "GET")
            if r.method == "GET":
                result = read(db, m, op, i, r.query_params)
            else:
                require(isinstance(r.data, dict), "Ожидается объект", 400)
                result = write(
                    db,
                    a,
                    u,
                    op,
                    i,
                    r.data,
                    r.headers.get("Idempotency-Key"),
                    r.method,
                    obj,
                )
            if isinstance(result, FileResponse):
                return result
            return Response(result)

    get = post = delete = request_api
