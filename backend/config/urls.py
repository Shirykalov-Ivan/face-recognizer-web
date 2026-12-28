from archive.http import (
    ROUTES,
    Archives,
    Endpoint,
    PasswordChange,
    Session,
    StorageStatus,
)
from archive.schema import schema
from django.http import JsonResponse
from django.urls import path

urlpatterns = [
    path("api/v1/session", Session.as_view()),
    path("api/v1/session/password", PasswordChange.as_view()),
    path("api/v1/storage", StorageStatus.as_view()),
    path("api/v1/archives", Archives.as_view()),
    path("api/v1/openapi.json", lambda request: JsonResponse(schema())),
]
for route, op, methods, roles in ROUTES:
    urlpatterns.append(
        path(
            "api/v1/archives/<int:a>/" + route,
            Endpoint.as_view(
                operation=op, roles=dict(zip(methods.split(), roles.split()))
            ),
        )
    )
