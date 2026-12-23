"""Add snapshots with their identities, accounts and grants"""

from collections.abc import Sequence

from alembic import op

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLES = """
CREATE TABLE snapshots (
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  organisation_id bigint NOT NULL REFERENCES organisations (id),
  name text NOT NULL,
  source text NOT NULL CHECK (source IN ('csv', 'connectors')),
  taken_on date NOT NULL,
  imported_by bigint,
  imported_at timestamptz NOT NULL,
  UNIQUE (organisation_id, id),
  UNIQUE (organisation_id, name),
  FOREIGN KEY (organisation_id, imported_by) REFERENCES users (organisation_id, id)
);

CREATE TABLE identities (
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  organisation_id bigint NOT NULL REFERENCES organisations (id),
  snapshot_id bigint NOT NULL,
  employee_id text NOT NULL,
  full_name text NOT NULL,
  email text NOT NULL,
  department text NOT NULL,
  status text NOT NULL CHECK (status IN ('active', 'terminated')),
  manager_employee_id text,
  UNIQUE (organisation_id, snapshot_id, id),
  UNIQUE (organisation_id, snapshot_id, employee_id),
  FOREIGN KEY (organisation_id, snapshot_id) REFERENCES snapshots (organisation_id, id)
);

CREATE TABLE accounts (
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  organisation_id bigint NOT NULL REFERENCES organisations (id),
  snapshot_id bigint NOT NULL,
  identity_id bigint,
  application text NOT NULL,
  username text NOT NULL,
  is_enabled boolean NOT NULL,
  mfa_enabled boolean,
  created_on date NOT NULL,
  last_sign_in_on date,
  last_sign_in_known boolean NOT NULL,
  CHECK (last_sign_in_known OR last_sign_in_on IS NULL),
  UNIQUE (organisation_id, id),
  UNIQUE (organisation_id, snapshot_id, application, username),
  FOREIGN KEY (organisation_id, snapshot_id) REFERENCES snapshots (organisation_id, id),
  FOREIGN KEY (organisation_id, snapshot_id, identity_id)
    REFERENCES identities (organisation_id, snapshot_id, id)
);

CREATE TABLE grants (
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  organisation_id bigint NOT NULL REFERENCES organisations (id),
  account_id bigint NOT NULL,
  entitlement text NOT NULL,
  is_privileged boolean NOT NULL,
  UNIQUE (organisation_id, id),
  UNIQUE (organisation_id, account_id, entitlement),
  FOREIGN KEY (organisation_id, account_id) REFERENCES accounts (organisation_id, id)
);
"""

NAMES = ("snapshots", "identities", "accounts", "grants")

# The trigger function comes from migration 0001. A saved snapshot can only be read.
PROTECTION = """
ALTER TABLE {table} ENABLE ROW LEVEL SECURITY;
ALTER TABLE {table} FORCE ROW LEVEL SECURITY;
CREATE POLICY organisation_isolation ON {table}
  USING (organisation_id = current_organisation_id());
CREATE TRIGGER append_only BEFORE UPDATE OR DELETE OR TRUNCATE ON {table}
  FOR EACH STATEMENT EXECUTE FUNCTION reject_change();
"""


def upgrade() -> None:
    op.execute(TABLES)
    for table in NAMES:
        op.execute(PROTECTION.format(table=table))


def downgrade() -> None:
    op.execute("DROP TABLE grants, accounts, identities, snapshots")
