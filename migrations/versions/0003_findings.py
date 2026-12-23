"""Add conflict rules and findings"""

from collections.abc import Sequence

from alembic import op

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLES = """
CREATE TABLE sod_rules (
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  organisation_id bigint NOT NULL REFERENCES organisations (id),
  application_a text NOT NULL,
  entitlement_a text NOT NULL,
  application_b text NOT NULL,
  entitlement_b text NOT NULL,
  reason text NOT NULL,
  UNIQUE (organisation_id, application_a, entitlement_a, application_b, entitlement_b)
);

-- These let a finding prove that its account is in the snapshot, and its grant in the account.
ALTER TABLE accounts ADD UNIQUE (organisation_id, snapshot_id, id);
ALTER TABLE grants ADD UNIQUE (organisation_id, account_id, id);

CREATE TABLE findings (
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  organisation_id bigint NOT NULL REFERENCES organisations (id),
  snapshot_id bigint NOT NULL,
  account_id bigint NOT NULL,
  grant_id bigint,
  rule text NOT NULL CHECK (rule IN (
    'LEAVER_ACTIVE', 'PRIV_NO_MFA', 'SOD_CONFLICT', 'ORPHAN_ACCOUNT',
    'REVOKED_STILL_PRESENT', 'DORMANT_ACCESS')),
  severity text NOT NULL CHECK (severity IN ('critical', 'high', 'medium')),
  facts jsonb NOT NULL,
  FOREIGN KEY (organisation_id, snapshot_id, account_id)
    REFERENCES accounts (organisation_id, snapshot_id, id),
  FOREIGN KEY (organisation_id, account_id, grant_id)
    REFERENCES grants (organisation_id, account_id, id)
);
CREATE INDEX findings_snapshot ON findings (organisation_id, snapshot_id, severity);
CREATE INDEX findings_account ON findings (organisation_id, account_id);
"""

PROTECTION = """
ALTER TABLE {table} ENABLE ROW LEVEL SECURITY;
ALTER TABLE {table} FORCE ROW LEVEL SECURITY;
CREATE POLICY organisation_isolation ON {table}
  USING (organisation_id = current_organisation_id());
"""

APPEND_ONLY = """
CREATE TRIGGER append_only BEFORE UPDATE OR DELETE OR TRUNCATE ON findings
  FOR EACH STATEMENT EXECUTE FUNCTION reject_change();
"""


def upgrade() -> None:
    op.execute(TABLES)
    for table in ("sod_rules", "findings"):
        op.execute(PROTECTION.format(table=table))
    op.execute(APPEND_ONLY)


def downgrade() -> None:
    op.execute("""
    DROP TABLE findings, sod_rules;
    ALTER TABLE grants DROP CONSTRAINT grants_organisation_id_account_id_id_key;
    ALTER TABLE accounts DROP CONSTRAINT accounts_organisation_id_snapshot_id_id_key;
    """)
