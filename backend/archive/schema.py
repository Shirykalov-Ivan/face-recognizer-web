def schema():
    from .http import ROUTES

    paths = {}
    fields = {
        "session": "username password",
        "password": "old_password new_password1 new_password2",
        "archives": "title",
        "events": "title day",
        "employee": "name code department archived",
        "employees": "name code department",
        "manual": "box employee_id",
        "references": "face_id",
        "decisions": "action group_version face_ids employee_id",
        "split": "group_version face_ids",
        "merge": "group_version face_ids target_id target_version",
        "unassign": "face_ids employee_id version",
        "members": "username role original",
        "settings": "analysis photo_days unknown_days audit_days quarantine_days backup_days",
        "detach": "event_id",
    }
    for route, op, methods, roles in [
        ("session", "session", "GET POST DELETE", "public public user"),
        ("session/password", "password", "POST", "user"),
        ("storage", "storage", "GET", "admin"),
        ("archives", "archives", "GET POST", "user admin"),
    ] + [
        ("archives/{archive_id}/" + p.replace("<int:i>", "{id}"), *rest)
        for p, *rest in ROUTES
    ]:
        path = "/api/v1/" + route
        paths[path] = {}
        for method, role in zip(methods.split(), roles.split()):
            params = [
                dict(
                    name=k, **{"in": "path"}, required=True, schema={"type": "integer"}
                )
                for k in ("archive_id", "id")
                if "{" + k + "}" in route
            ]
            if method != "GET":
                for name in ["X-CSRFToken"] + (
                    ["Idempotency-Key"]
                    if op
                    in ("items", "manual", "decisions", "merge", "split", "unassign")
                    else []
                ):
                    params.append(
                        {
                            "name": name,
                            "in": "header",
                            "required": not (
                                name == "Idempotency-Key" and op == "manual"
                            ),
                            "schema": {"type": "string"},
                        }
                    )
            elif op in (
                "events",
                "employees",
                "collection",
                "photos",
                "groups",
                "history",
                "batches",
                "photo",
            ):
                for name in [
                    "cursor",
                    "q",
                    "from",
                    "to",
                    "event",
                    "employee",
                    "state",
                    "min",
                    "archived",
                ]:
                    params.append(
                        {"name": name, "in": "query", "schema": {"type": "string"}}
                    )
            operation = {
                "operationId": method.lower() + "_" + op,
                "summary": op + " · " + role,
                "parameters": params,
                "responses": {
                    "200": {"description": "Успешно"},
                    "403": {"description": "Нет прав"},
                    "404": {"description": "Объект не найден"},
                    "409": {"description": "Конфликт версий или ключа"},
                },
            }
            if role == "public":
                operation["security"] = []
            if op == "storage":
                properties = {
                    name: {"type": "integer", "format": "int64", "minimum": 0}
                    for name in ("total_bytes", "used_bytes", "free_bytes")
                }
                properties["mount"] = {"type": "string", "enum": ["volume", "bind"]}
                operation["responses"]["200"] = {
                    "description": "Размер диска, занято и доступно приложению в байтах",
                    "content": {
                        "application/json": {
                            "schema": {
                                "type": "object",
                                "required": list(properties),
                                "properties": properties,
                            }
                        }
                    },
                }
                operation["responses"]["503"] = {"description": "Диск недоступен"}
            if op == "items":
                operation["requestBody"] = {
                    "required": True,
                    "content": {
                        "multipart/form-data": {
                            "schema": {
                                "type": "object",
                                "properties": {
                                    "file": {"type": "string", "format": "binary"}
                                },
                            }
                        }
                    },
                }
            elif method == "POST" or (method == "DELETE" and op == "references"):
                props = {}
                for k in fields.get(op, "").split():
                    t = (
                        "integer"
                        if k.endswith(("_id", "version", "_days"))
                        else "boolean"
                        if k in ("archived", "original", "analysis")
                        else "string"
                    )
                    props[k] = (
                        {
                            "type": "array",
                            "items": {
                                "type": "integer" if k == "face_ids" else "number"
                            },
                        }
                        if k in ("face_ids", "box")
                        else {"type": t}
                    )
                    if "password" in k:
                        props[k].update(format="password", writeOnly=True)
                if props:
                    operation["requestBody"] = {
                        "content": {
                            "application/json": {
                                "schema": {"type": "object", "properties": props}
                            }
                        }
                    }
            if op == "archives" and method == "POST":
                operation["responses"]["201"] = operation["responses"].pop("200")
            paths[path][method.lower()] = operation
    return {
        "openapi": "3.0.3",
        "info": {"title": "Фотоархив", "version": "1.0"},
        "paths": paths,
        "components": {
            "securitySchemes": {
                "session": {"type": "apiKey", "name": "sessionid", "in": "cookie"}
            }
        },
        "security": [{"session": []}],
    }
