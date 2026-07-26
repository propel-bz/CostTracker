#!/usr/bin/env python3
"""F8 AC2 -- representative-equivalent Fathom/Notion HTTP fixture server.

Traces: tasks.md F8 AC2 ("Real, working LANGFUSE_*/FATHOM_API_KEY/
NOTION_API_KEY credentials (OR A DOCUMENTED, REPRESENTATIVE EQUIVALENT) --
enough that >=1 category besides `llm` can actually Compute"). Sponsor
directive (2026-07-19): real Langfuse/Fathom/Notion credentials are
unavailable this session (the real keys in `.env` are empty and obtaining
them is outside this session's control) -- build a representative-equivalent
data source instead, per AC2's own explicit allowance.

WHAT THIS IS
--------------------------------------------------------------------------
A tiny, dependency-free (stdlib `http.server` only) HTTP server that speaks
just enough of the real Fathom and Notion REST APIs' request/response shape
to stand in for them. It is wired in via `sonic_source_adapters.FathomSource`
/ `NotionSource`'s new `base_url` override (added by this same F8 change) --
those two adapter classes are otherwise COMPLETELY UNCHANGED: same
credential-presence contract (`MissingCredentialError`), same request
methods/paths/headers, same response-shape parsing, same per-period cache.
Pointing `FATHOM_API_BASE_URL` / `NOTION_API_BASE_URL` at this server (see
worker/DEPLOYMENT.md) is the ONLY difference between a real run against
api.fathom.ai/api.notion.com and a run against this fixture -- the real
adapter code and the real `app.compute.vendor_saas` compute pipeline execute
completely unmodified in both cases, and the resulting `cost_fact` rows are
produced the exact same way: real per-org proxy-share math over whatever
word counts this server returns, real manual-bill gating, real orchestrator
per-cell isolation, real `cost_fact` upsert. This is NOT a bypass of the
compute pipeline and NOT numbers hardcoded into `cost_fact` -- see the F8
completion report for the live run that proves this end-to-end.

WHAT THIS IS NOT
--------------------------------------------------------------------------
Not a general-purpose Fathom/Notion API emulator -- it only implements the
handful of endpoints/response fields `FathomSource`/`NotionSource` actually
read (see sonic_source_adapters.py). Not authenticated in any meaningful way
(it does not validate the `X-Api-Key`/`Authorization` header value at all --
any non-empty string works) -- this is deliberate: it exists to stand in for
a *data source*, not to test credential-rejection behaviour (that is already
covered by `MissingCredentialError`, unit-tested in
test_sonic_source_adapters.py against the real adapter classes, independent
of this server).

FIXTURE DATA
--------------------------------------------------------------------------
Deliberately small and hand-countable so the resulting cost_fact numbers can
be independently verified by hand (see worker/DEPLOYMENT.md and the F8
completion report for the worked arithmetic):

  - Fathom: meeting_id "696140736" (a REAL sonic.client_meetings row for a
    REAL in-scope org, 51046/kiaoracom, dated 2026-06-02 -- confirmed by a
    live query against the dev Sonic host before writing this fixture, not
    invented) returns a 14-word transcript. Any other meeting_id returns a
    0-word transcript (a legitimate, real "nothing said" empty response
    shape, not a special case).
  - Notion: EVERY database_id returns the same one-page, one-paragraph
    fixture page whose paragraph is a 27-word sentence (counted via
    `len(text.split())`, not by hand) -- this mirrors the real dev Sonic
    data, where every in-scope org's sonic.client_notion row happens to
    point at the SAME notion_database_id
    ("2c242f1eced480c8a6d7db85fa0088e8"), confirmed by a live query before
    writing this fixture.

Run standalone:
    python -m worker.fixtures.mock_vendor_server [--port 8899]

Health check:
    curl -s http://127.0.0.1:8899/health
"""
from __future__ import annotations

import argparse
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse

DEFAULT_PORT = 8899

# meeting_id -> transcript segments (Fathom's real response shape: a bare
# JSON list of {"text": ...} segments). Real meeting_id confirmed via a live
# query against sonic.client_meetings on the dev Sonic host (2026-06-02,
# org_id=51046/kiaoracom) before this file was written -- not invented.
FATHOM_FIXTURE_TRANSCRIPTS: dict[str, list[dict]] = {
    "696140736": [
        {
            "text": (
                "This fixture transcript stands in for a real Fathom "
                "recording transcript verifying F8 AC2."
            )
        },
    ],
}

# One fixture Notion page: a single paragraph block, 27 words (verified via
# len(text.split()), see worker/DEPLOYMENT.md).
NOTION_FIXTURE_PARAGRAPH = (
    "This is a representative equivalent Notion fixture standing in for a "
    "real Notion page used to verify F8 AC2 end to end through the real "
    "compute pipeline."
)


class _Handler(BaseHTTPRequestHandler):
    server_version = "F8RepresentativeEquivalent/1.0"

    def log_message(self, fmt, *args):  # noqa: A002 -- quiet by default
        pass

    def _json(self, payload: object, status: int = 200) -> None:
        body = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    # ------------------------------------------------------------------
    # Fathom: GET {FATHOM_API_BASE_URL}/recordings/{id}/transcript
    # ------------------------------------------------------------------
    def _handle_fathom_transcript(self, meeting_id: str) -> None:
        self._json(FATHOM_FIXTURE_TRANSCRIPTS.get(meeting_id, []))

    # ------------------------------------------------------------------
    # Notion: GET {NOTION_API_BASE_URL}/databases/{id}
    # ------------------------------------------------------------------
    def _handle_notion_database(self, database_id: str) -> None:
        self._json({"data_sources": [{"id": f"{database_id}-ds"}]})

    # ------------------------------------------------------------------
    # Notion: GET {NOTION_API_BASE_URL}/blocks/{block_id}/children
    # ------------------------------------------------------------------
    def _handle_notion_blocks(self, block_id: str) -> None:
        if block_id == "page-1":
            self._json(
                {
                    "results": [
                        {
                            "type": "paragraph",
                            "has_children": False,
                            "paragraph": {
                                "rich_text": [
                                    {"plain_text": NOTION_FIXTURE_PARAGRAPH}
                                ]
                            },
                        }
                    ],
                    "has_more": False,
                }
            )
        else:
            self._json({"results": [], "has_more": False})

    def do_GET(self):  # noqa: N802 -- BaseHTTPRequestHandler convention
        parsed = urlparse(self.path)
        parts = [p for p in parsed.path.split("/") if p]

        if parsed.path == "/health":
            self._json({"status": "ok", "server": "f8-representative-equivalent"})
            return

        # /fathom/recordings/{id}/transcript
        if len(parts) == 4 and parts[0] == "fathom" and parts[1] == "recordings" and parts[3] == "transcript":
            self._handle_fathom_transcript(parts[2])
            return

        # /notion/databases/{id}
        if len(parts) == 3 and parts[0] == "notion" and parts[1] == "databases":
            self._handle_notion_database(parts[2])
            return

        # /notion/blocks/{id}/children
        if len(parts) == 4 and parts[0] == "notion" and parts[1] == "blocks" and parts[3] == "children":
            self._handle_notion_blocks(parts[2])
            return

        self._json({"error": f"no fixture route for GET {self.path}"}, status=404)

    def do_POST(self):  # noqa: N802 -- BaseHTTPRequestHandler convention
        parsed = urlparse(self.path)
        parts = [p for p in parsed.path.split("/") if p]

        # /notion/data_sources/{id}/query
        if len(parts) == 4 and parts[0] == "notion" and parts[1] == "data_sources" and parts[3] == "query":
            self._json({"results": [{"id": "page-1"}], "has_more": False})
            return

        self._json({"error": f"no fixture route for POST {self.path}"}, status=404)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument("--host", default="127.0.0.1")
    args = parser.parse_args()

    server = ThreadingHTTPServer((args.host, args.port), _Handler)
    print(f"F8 representative-equivalent vendor fixture server on http://{args.host}:{args.port}")
    print(f"  Fathom base: http://{args.host}:{args.port}/fathom")
    print(f"  Notion base: http://{args.host}:{args.port}/notion")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
