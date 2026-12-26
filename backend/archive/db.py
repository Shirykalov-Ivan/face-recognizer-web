import json
import os
from contextlib import contextmanager
from hashlib import sha256

import psycopg
from psycopg.rows import dict_row


class Problem(Exception):
    def __init__(self, status, detail):
        self.status = status
        self.detail = detail
        super().__init__(detail)


def require(
    condition,
    detail="Данные изменились. Обновите страницу и проверьте выделение.",
    status=409,
):
    if not condition:
        raise Problem(status, detail)


def number(value):
    require(
        type(value) in (str, int)
        and str(value).isascii()
        and str(value).isdigit()
        and len(str(value)) <= 18
        and int(value) > 0,
        "Некорректный идентификатор",
        400,
    )
    return int(value)


def field(data, key, limit=150, optional=False):
    val = data.get(key, "")
    require(
        isinstance(val, str)
        and (optional or val.strip())
        and len(val) <= limit
        and "\x00" not in val,
        "Проверьте заполнение полей",
        400,
    )
    return val.strip()


def key_of(key):
    require(isinstance(key, str) and 8 <= len(key) <= 100, "Нужен ключ повтора", 400)
    return key


class DB:
    def __init__(self, conn):
        self.conn = conn

    def all(self, sql, *params):
        cur = self.conn.execute(sql, params)
        return cur.fetchall() if cur.description else []

    def one(self, sql, *params):
        rows = self.all(sql, *params)
        return rows[0] if rows else None

    def get(self, sql, *params):
        row = self.one(sql, *params)
        require(row, "Объект не найден", 404)
        return row

    def replay(self, archive, user, key, payload):
        key_of(key)
        fingerprint = sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()
        previous = self.one(
            "SELECT result,fingerprint FROM history WHERE archive_id=%s AND actor=%s AND client_key=%s",
            archive,
            user,
            key,
        )
        if previous:
            require(
                previous["fingerprint"] == fingerprint, "Ключ повтора уже использован"
            )
            return previous["result"], fingerprint
        return None, fingerprint

    def remember(self, history_id, key, fingerprint, result):
        self.all(
            "UPDATE history SET client_key=%s,fingerprint=%s,result=%s WHERE id=%s",
            key,
            fingerprint,
            json.dumps(result),
            history_id,
        )

    def audit(self, a, u, action, snapshot=None):
        return self.get(
            "INSERT INTO history(archive_id,actor,action,snapshot) VALUES(%s,%s,%s,%s) RETURNING id",
            a,
            u,
            action,
            json.dumps(snapshot) if snapshot else None,
        )["id"]


@contextmanager
def transaction():
    with psycopg.connect(
        dbname=os.environ.get("POSTGRES_DB", "archive"),
        user=os.environ.get("POSTGRES_USER", "archive"),
        password=os.environ.get("POSTGRES_PASSWORD", ""),
        host=os.environ.get("POSTGRES_HOST", "db"),
        port=os.environ.get("POSTGRES_PORT", "5432"),
        row_factory=dict_row,
        connect_timeout=5,
    ) as conn:
        yield DB(conn)


def access(db, a, u, level="reader", write=False):
    if write:
        # Acquire the archive lock before reading permissions. A revocation may
        # have committed while this request was waiting for another editor.
        db.get(
            "SELECT id FROM archives WHERE id=%s AND EXISTS (SELECT 1 FROM memberships WHERE archive_id=%s AND user_id=%s) FOR UPDATE",
            a,
            a,
            u,
        )
    m = db.get(
        """SELECT a.*,m.role,m.original FROM archives a JOIN memberships m ON m.archive_id=a.id
    WHERE a.id=%s AND m.user_id=%s""",
        a,
        u,
    )
    levels = ["reader", "editor", "manager"]
    require(levels.index(m["role"]) >= levels.index(level), "Недостаточно прав", 403)
    return m


def page(db, sql, params, cursor, size=40):
    rows = db.all(
        "SELECT * FROM (" + sql + ") p WHERE p.id<%s ORDER BY p.id DESC LIMIT %s",
        *params,
        number(cursor) if cursor else 9223372036854775807,
        size + 1,
    )
    return {
        "results": rows[:size],
        "next": rows[size - 1]["id"] if len(rows) > size else None,
    }
