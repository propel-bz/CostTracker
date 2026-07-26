"""Web skeleton package (W1): FastAPI app serving both the JSON API and
server-rendered pages from the same handlers (R18; plan.md "Web layer:
FastAPI").

Deliberately NO auth in this package or anywhere under it (ADR-0005): no
login screen, no session/role check, no "authorized vs not authorized"
response class -- only "data" vs "no data yet". See app/web/config.py for
the internal-only bind enforcement (ADR-0005 control 1) and
app/web/routes.py for the route-table introspection used by V2's R17
route-table test.
"""
