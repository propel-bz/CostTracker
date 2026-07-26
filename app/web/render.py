"""Same-handler JSON/HTML content negotiation (W1 AC1).

plan.md: "Web layer: FastAPI -- the API-is-the-contract design (R18) makes a
JSON-first framework the clean fit, and it serves the server-rendered pages
from the same handlers." This module is that mechanism: one route function
computes its data once and calls `render()`, which returns JSON to API
callers (curl, scripts, the R18 "independently callable" contract) and an
HTML page to browsers, from that single call site -- never two parallel
route trees for the same data.

No auth branching lives here or anywhere in this module (ADR-0005): the only
axis `render()` decides on is response *format*, never "authorized vs not
authorized".
"""
from __future__ import annotations

from typing import Any, Callable, Optional, Union

from fastapi import Request
from fastapi.encoders import jsonable_encoder
from fastapi.responses import HTMLResponse, JSONResponse, Response

HtmlSource = Union[str, Callable[[], str]]


def wants_html(request: Request) -> bool:
    """Decide response format for this request.

    `?format=json` / `?format=html` are an explicit, unambiguous override
    (useful for tests and for a link a human can force either way). Absent
    that, this follows the `Accept` header: a browser's default
    (`text/html,application/xhtml+xml,...`) asks for HTML; a JSON/API caller
    (`application/json`, or no `Accept` at all / `curl`'s `*/*`) gets JSON --
    JSON is the contract (R18) and stays the default.
    """
    fmt = request.query_params.get("format")
    if fmt == "json":
        return False
    if fmt == "html":
        return True
    accept = request.headers.get("accept", "")
    return "text/html" in accept and "application/json" not in accept


def render(
    request: Request,
    *,
    data: Any,
    html: Optional[HtmlSource] = None,
    status_code: int = 200,
) -> Response:
    """Render `data` as JSON, or as `html` when the request wants HTML and an
    `html` source was supplied. `html` may be a literal string or a
    zero-arg callable (so callers can defer building markup unless it's
    actually needed).

    Falls back to JSON if HTML was requested but the handler didn't supply
    an `html` source -- every handler is JSON-capable by construction
    (R18); not every handler has a page built yet (that's W2/W4-W10), and
    that gap must never mean "unreachable", only "not rendered as HTML yet".
    """
    if html is not None and wants_html(request):
        body = html() if callable(html) else html
        return HTMLResponse(content=body, status_code=status_code)
    return JSONResponse(content=jsonable_encoder(data), status_code=status_code)
