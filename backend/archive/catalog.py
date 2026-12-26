from datetime import date

from .db import field, number, page, require
from .imports import changed
from .recognition import MODEL


def when(value):
    try:
        return date.fromisoformat(str(value))
    except ValueError:
        require(False, "Неверная дата", 400)


def filters(q, params, alias="e"):
    parts = ""
    if q.get("event"):
        parts += f" AND {alias}.id=%s"
        params.append(number(q["event"]))
    for k, op in [("from", ">="), ("to", "<=")]:
        if q.get(k):
            parts += f" AND {alias}.day{op}%s"
            params.append(when(q[k]))
    return parts


def employee_list(db, a, q, reader):
    args = [a, q.get("q", "")[:150]]
    sql = """SELECT s.id,s.name,s.department,s.code,s.archived,
        (SELECT count(DISTINCT photo_id) FROM faces WHERE employee_id=s.id) total
        FROM employees s WHERE s.archive_id=%s
        AND strpos(lower(concat_ws(' ',s.name,s.code,s.department)),lower(%s))>0"""
    if reader:
        sql += " AND NOT s.archived AND EXISTS (SELECT 1 FROM faces WHERE employee_id=s.id)"
    elif not q.get("archived"):
        sql += " AND NOT s.archived"
    return page(db, sql, args, q.get("cursor"))


def save_employee(db, a, u, d, i=None):
    vals = [
        field(d, "name"),
        field(d, "code", 50),
        field(d, "department", optional=True),
    ]
    if not i:
        row = db.get(
            """INSERT INTO employees(name,code,department,archive_id)
            VALUES(%s,%s,%s,%s) RETURNING *""",
            *vals,
            a,
        )
    else:
        row = db.get(
            """UPDATE employees SET name=%s,code=%s,department=%s,archived=%s
            WHERE archive_id=%s AND id=%s RETURNING *""",
            *vals,
            d.get("archived") is True,
            a,
            i,
        )
        changed(db, a, True)
    db.audit(a, u, "employee")
    return row


def references(db, a, i):
    return db.all(
        "SELECT face_id id FROM exemplars WHERE archive_id=%s AND employee_id=%s ORDER BY face_id",
        a,
        i,
    )


def photos(db, a, q, employee_id=None, reader=False):
    args = [a]
    sql = """SELECT p.id,p.status,p.width,p.height,p.preview IS NOT NULL ready,
          (SELECT jsonb_agg(jsonb_build_object('id',e.id,'title',e.title,'day',e.day) ORDER BY e.day DESC)
             FROM event_photos ep JOIN events e ON ep.event_id=e.id WHERE ep.photo_id=p.id) events
          FROM photos p WHERE p.archive_id=%s"""
    if employee_id:
        sql += " AND EXISTS (SELECT 1 FROM faces f WHERE f.photo_id=p.id AND f.employee_id=%s)"
        args.append(employee_id)
        if reader:
            sql += " AND EXISTS(SELECT 1 FROM employees WHERE id=%s AND NOT archived)"
            args.append(employee_id)
    cond = filters(q, args)
    if cond:
        sql += (
            " AND EXISTS (SELECT 1 FROM event_photos ep JOIN events e ON e.id=ep.event_id WHERE ep.photo_id=p.id"
            + cond
            + ")"
        )
    result = page(db, sql, args, q.get("cursor"))
    if reader:
        for p in result["results"]:
            p.pop("status")
    return result


def photo_info(db, a, i, reader, employee_id):
    p = db.get(
        "SELECT id,width,height,preview IS NOT NULL ready FROM photos WHERE archive_id=%s AND id=%s",
        a,
        i,
    )
    if reader:
        p["faces"] = db.all(
            """SELECT box FROM faces f JOIN employees s ON f.employee_id=s.id
          WHERE photo_id=%s AND s.id=%s AND NOT s.archived""",
            i,
            number(employee_id),
        )
        require(p["faces"], "Объект не найден", 404)
    else:
        p["faces"] = db.all(
            """SELECT f.id,f.group_id,f.box,f.employee_id,s.name,s.code,f.version,
            EXISTS(SELECT 1 FROM exemplars WHERE face_id=f.id) approved,
            (f.quality>=0.35 AND EXISTS(SELECT 1 FROM embeddings WHERE face_id=f.id AND model=%s)) eligible
            FROM faces f LEFT JOIN employees s ON s.id=f.employee_id WHERE f.photo_id=%s AND NOT f.ignored ORDER BY f.id""",
            MODEL,
            i,
        )
        p["events"] = db.all(
            "SELECT e.id,e.title,e.day FROM events e JOIN event_photos ep ON ep.event_id=e.id WHERE ep.photo_id=%s ORDER BY e.day",
            i,
        )
    return p


def media(db, m, kind, i):
    if kind == "crop":
        return db.get(
            "SELECT crop FROM faces WHERE archive_id=%s AND id=%s", m["id"], i
        )["crop"]
    require(kind != "original" or m["original"], "Нет права на скачивание", 403)
    sql = "SELECT original,preview,thumb FROM photos WHERE archive_id=%s AND id=%s AND preview IS NOT NULL"
    if m["role"] == "reader":
        sql += " AND EXISTS(SELECT 1 FROM faces f JOIN employees s ON f.employee_id=s.id WHERE f.photo_id=photos.id AND NOT s.archived)"
    return db.get(sql, m["id"], i)[kind]


def group_list(db, a, q):
    args = [a]
    sql = """SELECT g.id,g.event_id,g.version,g.deferred,e.title,e.day,count(*) total,
            (array_agg(f.id ORDER BY f.quality DESC,f.id))[1:3] covers
            FROM clusters g JOIN events e ON e.id=g.event_id JOIN faces f ON f.group_id=g.id
            WHERE g.archive_id=%s""" + filters(q, args)
    if q.get("state") != "all":
        sql += " AND g.deferred=%s"
        args.append(q.get("state") == "deferred")
    sql += " GROUP BY g.id,e.id HAVING count(*)>=%s"
    args.append(number(q.get("min") or 1))
    return page(db, sql, args, q.get("cursor"))


def detail(db, a, i):
    g = db.get(
        """SELECT g.id,g.event_id,g.version,g.deferred,e.title,e.day FROM clusters g
        JOIN events e ON e.id=g.event_id WHERE g.archive_id=%s AND g.id=%s""",
        a,
        i,
    )
    g["faces"] = db.all(
        """SELECT f.id,f.photo_id,f.manual,f.quality,s.id candidate_id,s.name,s.code,r.score
        FROM faces f JOIN archives a ON a.id=f.archive_id
        LEFT JOIN suggestions r ON r.face_id=f.id AND r.gallery=a.gallery AND a.analysis AND r.model=%s
        AND (SELECT calibrated FROM workers WHERE seen>now()-interval '100 seconds' ORDER BY seen DESC LIMIT 1)
        LEFT JOIN employees s ON s.id=r.employee_id AND NOT s.archived
        WHERE f.group_id=%s ORDER BY f.id""",
        MODEL,
        i,
    )
    choices = {f["candidate_id"] for f in g["faces"]}
    g["candidate_id"] = next(iter(choices)) if len(choices) == 1 else None
    return g


def settings(db, a, u, d):
    values = []
    for name in [
        "photo_days",
        "unknown_days",
        "audit_days",
        "quarantine_days",
        "backup_days",
    ]:
        val = number(d[name]) if d.get(name) else None
        require(val is None or val <= 36500, "Допустимо до 36500 дней", 400)
        values.append(val)
    require(values[3], "Укажите срок карантина", 400)
    db.all(
        """UPDATE archives SET photo_days=%s,unknown_days=%s,audit_days=%s,quarantine_days=%s,backup_days=%s,
            analysis=%s WHERE id=%s""",
        *values,
        d.get("analysis") is True,
        a,
    )
    changed(db, a, True)
    db.audit(a, u, "settings")


def member(db, a, u, d):
    person = db.get(
        "SELECT id FROM auth_user WHERE username=%s AND is_active", field(d, "username")
    )["id"]
    require(person != u, "Нельзя менять свои права")
    role = d.get("role")
    require(role in ("reader", "editor", "manager", "remove"), "Проверьте роль", 400)
    if role == "remove":
        db.all("DELETE FROM memberships WHERE archive_id=%s AND user_id=%s", a, person)
    else:
        db.all(
            """INSERT INTO memberships VALUES(%s,%s,%s,%s) ON CONFLICT(archive_id,user_id)
            DO UPDATE SET role=excluded.role,original=excluded.original""",
            a,
            person,
            role,
            d.get("original") is True,
        )
    db.audit(a, u, "membership")
