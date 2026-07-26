"""Route-table introspection (W1 AC4).

`route_table(app)` is the single supported way to inspect what this app
actually exposes -- both for humans and for later verification tickets. V2
(R17, plan.md line 403: enforced by a route-table test rather than by
scanning source text) is specified to enforce its "not even an empty
placeholder" rule this way once a real route table exists. This module is
that seam.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import List

from fastapi import FastAPI
from fastapi.routing import APIRoute


@dataclass(frozen=True)
class RouteInfo:
    path: str
    methods: tuple
    name: str


def route_table(app: FastAPI) -> List[RouteInfo]:
    """Return every application-defined HTTP route, sorted by path then method.

    Only `APIRoute` entries are included (i.e. handlers registered via
    `@app.get`/`@app.post`/etc. or an `APIRouter`) -- this deliberately
    excludes framework-internal routes (e.g. the OpenAPI/docs routes Starlette
    mounts) that are not part of this app's own surface.
    """
    routes = [
        RouteInfo(
            path=route.path,
            methods=tuple(sorted(route.methods or ())),
            name=route.name,
        )
        for route in app.routes
        if isinstance(route, APIRoute)
    ]
    return sorted(routes, key=lambda r: (r.path, r.methods))


def route_paths(app: FastAPI) -> List[str]:
    """Convenience accessor: the distinct set of paths in the route table,
    sorted. Useful for a route-table test that only needs "does any route
    exist at this path", e.g. V2's R17 surface check.
    """
    return sorted({r.path for r in route_table(app)})
