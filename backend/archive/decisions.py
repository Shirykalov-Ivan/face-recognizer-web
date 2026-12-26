from .db import number, require
from .imports import changed, new_group
from .recognition import MODEL


def employee(db, a, i):
    return db.get(
        "SELECT * FROM employees WHERE archive_id=%s AND id=%s AND NOT archived",
        a,
        number(i),
    )


def group(db, a, i, v):
    row = db.get(
        "SELECT * FROM clusters WHERE archive_id=%s AND id=%s FOR UPDATE", a, number(i)
    )
    require(row["version"] == number(v))
    return row


def approve(db, a, u, e, f, remove):
    if remove:
        db.get(
            "DELETE FROM exemplars WHERE archive_id=%s AND employee_id=%s AND face_id=%s RETURNING face_id",
            a,
            e,
            f,
        )
    else:
        employee(db, a, e)
        require(
            db.one(
                """SELECT 1 FROM faces f JOIN embeddings v ON v.face_id=f.id
            WHERE f.id=%s AND f.archive_id=%s AND f.employee_id=%s AND v.model=%s AND f.quality>=0.35""",
                f,
                a,
                e,
                MODEL,
            ),
            "Нужен подтверждённый чёткий фрагмент с вектором",
        )
        require(
            db.get("SELECT count(*) n FROM exemplars WHERE employee_id=%s", e)["n"] < 8,
            "Максимум 8 образцов",
        )
        db.all(
            "INSERT INTO exemplars VALUES(%s,%s,%s,%s) ON CONFLICT DO NOTHING",
            a,
            f,
            e,
            u,
        )
    changed(db, a, True)
    db.audit(a, u, "revoke" if remove else "reference")


def decide(db, a, u, g, action, data, key):
    old, fingerprint = db.replay(a, u, key, [g, action, data])
    if old is not None:
        return old
    result = apply_decision(db, a, u, g, action, data)
    db.remember(result["decision_id"], key, fingerprint, result)
    return result


def apply_decision(db, a, u, g, action, data):
    require(
        action
        in (
            "assign",
            "ignore",
            "reject",
            "split",
            "merge",
            "defer",
            "resume",
            "unassign",
        ),
        "Неизвестная операция",
        400,
    )
    groups = []
    if action != "unassign":
        src = group(db, a, g, data.get("group_version"))
        groups = [src]
    ids = data.get("face_ids")
    require(
        isinstance(ids, list) and 0 < len(ids) <= 5000, "Выберите от 1 до 5000 лиц", 400
    )
    ids = sorted(map(number, ids))
    before = db.all(
        """SELECT id,group_id,employee_id,ignored,version FROM faces
        WHERE archive_id=%s AND id=ANY(%s) ORDER BY id FOR UPDATE""",
        a,
        ids,
    )
    require(len(before) == len(ids))
    reject = None
    examples = False
    if action == "unassign":
        require(
            len(ids) == 1
            and before[0]["employee_id"] == number(data.get("employee_id"))
            and before[0]["version"] == number(data.get("version"))
        )
        p = db.get(
            "SELECT event_id FROM photos WHERE id=(SELECT photo_id FROM faces WHERE id=%s)",
            ids[0],
        )
        target = new_group(db, a, p["event_id"], True)
        groups = [group(db, a, target, 1)]
        examples = bool(
            db.one("DELETE FROM exemplars WHERE face_id=%s RETURNING face_id", ids[0])
        )
        db.all(
            "UPDATE faces SET group_id=%s,employee_id=NULL WHERE id=%s", target, ids[0]
        )
    else:
        require(all(f["group_id"] == g for f in before))
        if action in ("assign", "reject"):
            e = employee(db, a, data.get("employee_id"))["id"]
            if action == "assign":
                db.all(
                    "UPDATE faces SET group_id=NULL,employee_id=%s WHERE id=ANY(%s)",
                    e,
                    ids,
                )
            else:
                reject = e
                require(
                    not db.one(
                        "SELECT 1 FROM rejections WHERE employee_id=%s AND face_id=ANY(%s)",
                        e,
                        ids,
                    )
                )
                db.all(
                    "INSERT INTO rejections SELECT archive_id,id,%s FROM faces WHERE id=ANY(%s)",
                    e,
                    ids,
                )
        elif action == "ignore":
            db.all("UPDATE faces SET group_id=NULL,ignored=true WHERE id=ANY(%s)", ids)
        elif action in ("defer", "resume"):
            db.all("UPDATE clusters SET deferred=%s WHERE id=%s", action == "defer", g)
        else:
            if action == "split":
                require(
                    db.one(
                        "SELECT 1 FROM faces WHERE group_id=%s AND NOT (id=ANY(%s))",
                        g,
                        ids,
                    ),
                    "Выберите часть группы",
                )
                target = new_group(db, a, src["event_id"], True)
                groups.append(group(db, a, target, 1))
            else:
                dest = group(db, a, data.get("target_id"), data.get("target_version"))
                target = dest["id"]
                require(
                    target != g
                    and src["event_id"] == dest["event_id"]
                    and db.one("SELECT 1 FROM faces WHERE group_id=%s", target),
                    "Выберите другую группу той же съёмки",
                )
                groups.append(dest)
            db.all("UPDATE clusters SET locked=true WHERE id=ANY(%s)", [g, target])
            db.all("UPDATE faces SET group_id=%s WHERE id=ANY(%s)", target, ids)
    db.all(
        "UPDATE clusters SET version=version+1 WHERE id=ANY(%s)",
        [x["id"] for x in groups],
    )
    db.all("UPDATE faces SET version=version+1 WHERE id=ANY(%s)", ids)
    db.all("DELETE FROM suggestions WHERE face_id=ANY(%s)", ids)
    changed(db, a, examples)
    snapshot = {
        "groups": groups,
        "faces": before,
        "reject": reject,
        "reference": examples,
        "employee_id": number(data.get("employee_id"))
        if action in ("assign", "reject", "unassign")
        else None,
    }
    return {"count": len(ids), "decision_id": db.audit(a, u, action, snapshot)}


def undo(db, a, u, i):
    item = db.get(
        "SELECT * FROM history WHERE archive_id=%s AND id=%s FOR UPDATE", a, i
    )
    state = item["snapshot"]
    require(state and not item["undone"], "Нельзя отменить эту операцию")
    for g in state["groups"]:
        group(db, a, g["id"], g["version"] + 1)
        db.all(
            "UPDATE clusters SET version=version+1,locked=%s,deferred=%s WHERE id=%s",
            g["locked"],
            g["deferred"],
            g["id"],
        )
    ids = [f["id"] for f in state["faces"]]
    revoked = db.all(
        "DELETE FROM exemplars WHERE archive_id=%s AND face_id=ANY(%s) RETURNING face_id",
        a,
        ids,
    )
    db.all("DELETE FROM suggestions WHERE face_id=ANY(%s)", ids)
    if state["reject"]:
        require(
            len(
                db.all(
                    "DELETE FROM rejections WHERE employee_id=%s AND face_id=ANY(%s) RETURNING face_id",
                    state["reject"],
                    ids,
                )
            )
            == len(ids)
        )
    for f in state["faces"]:
        if f["employee_id"]:
            employee(db, a, f["employee_id"])
        require(
            db.one(
                """UPDATE faces SET group_id=%s,employee_id=%s,ignored=%s,version=version+1
             WHERE archive_id=%s AND id=%s AND version=%s RETURNING id""",
                f["group_id"],
                f["employee_id"],
                f["ignored"],
                a,
                f["id"],
                f["version"] + 1,
            )
        )
    if state["reference"]:
        approve(db, a, u, state["faces"][0]["employee_id"], ids[0], False)
    db.all("UPDATE history SET undone=true WHERE id=%s", i)
    db.audit(a, u, "undo", None)
    changed(db, a, bool(revoked))
    return {"count": len(ids)}
