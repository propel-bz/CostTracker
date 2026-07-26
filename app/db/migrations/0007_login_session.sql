-- T5: login_session -- homegrown short-TTL session tokens (R15). Table
-- shape is unconditional (only finops_role_grant's shape is pending T1);
-- auth code itself (T17/T21) remains BLOCKED on T1 regardless.
--
-- Traces: R14, R15 (spec.md); Data Model Changes, RK5 (plan.md).

CREATE TABLE IF NOT EXISTS login_session (
    token         TEXT PRIMARY KEY,
    sonic_user_id INTEGER NOT NULL,
    role          TEXT NOT NULL CHECK (role IN ('finops-admin', 'finops-read')),
    issued_at     TIMESTAMPTZ NOT NULL DEFAULT now(),
    expires_at    TIMESTAMPTZ NOT NULL
);

-- Supports short-TTL expiry sweeps (RK5). Not literally in T5's AC text.
CREATE INDEX IF NOT EXISTS idx_login_session_expires_at ON login_session (expires_at);
