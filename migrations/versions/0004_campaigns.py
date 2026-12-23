"""Add campaigns, review items and decisions"""

from collections.abc import Sequence

from alembic import op

revision: str = "0004"
down_revision: str | None = "0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLES = """
CREATE TABLE campaigns (
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  organisation_id bigint NOT NULL REFERENCES organisations (id),
  snapshot_id bigint NOT NULL,
  name text NOT NULL,
  applications jsonb NOT NULL
    CHECK (jsonb_typeof(applications) = 'array' AND applications <> '[]'),
  scope text NOT NULL CHECK (scope IN ('all', 'flagged_and_privileged')),
  fallback_reviewer_id bigint NOT NULL,
  due_on date NOT NULL,
  status text NOT NULL CHECK (status IN ('open', 'closed')),
  created_by bigint NOT NULL,
  created_at timestamptz NOT NULL,
  closed_by bigint,
  closed_at timestamptz,
  CHECK ((status = 'closed') = (closed_by IS NOT NULL)),
  CHECK ((status = 'closed') = (closed_at IS NOT NULL)),
  UNIQUE (organisation_id, id),
  UNIQUE (organisation_id, name),
  FOREIGN KEY (organisation_id, snapshot_id) REFERENCES snapshots (organisation_id, id),
  FOREIGN KEY (organisation_id, fallback_reviewer_id) REFERENCES users (organisation_id, id),
  FOREIGN KEY (organisation_id, created_by) REFERENCES users (organisation_id, id),
  FOREIGN KEY (organisation_id, closed_by) REFERENCES users (organisation_id, id)
);

CREATE TABLE review_items (
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  organisation_id bigint NOT NULL REFERENCES organisations (id),
  campaign_id bigint NOT NULL,
  grant_id bigint NOT NULL,
  reviewer_id bigint NOT NULL,
  suggestion text CHECK (suggestion IN ('keep', 'revoke')),
  template_draft text,
  UNIQUE (organisation_id, id),
  UNIQUE (organisation_id, campaign_id, grant_id),
  FOREIGN KEY (organisation_id, campaign_id) REFERENCES campaigns (organisation_id, id),
  FOREIGN KEY (organisation_id, grant_id) REFERENCES grants (organisation_id, id),
  FOREIGN KEY (organisation_id, reviewer_id) REFERENCES users (organisation_id, id)
);
CREATE INDEX review_items_reviewer ON review_items (organisation_id, reviewer_id, campaign_id);

CREATE TABLE decisions (
  id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  organisation_id bigint NOT NULL REFERENCES organisations (id),
  review_item_id bigint NOT NULL,
  outcome text NOT NULL CHECK (outcome IN ('keep', 'revoke')),
  reason text CHECK (char_length(reason) BETWEEN 10 AND 500),
  used_ai_draft boolean NOT NULL DEFAULT false,
  decided_by bigint NOT NULL,
  decided_at timestamptz NOT NULL,
  CHECK (outcome = 'keep' OR reason IS NOT NULL),
  FOREIGN KEY (organisation_id, review_item_id) REFERENCES review_items (organisation_id, id),
  FOREIGN KEY (organisation_id, decided_by) REFERENCES users (organisation_id, id)
);
CREATE INDEX decisions_item ON decisions (organisation_id, review_item_id, id);
"""

PROTECTION = """
ALTER TABLE {table} ENABLE ROW LEVEL SECURITY;
ALTER TABLE {table} FORCE ROW LEVEL SECURITY;
CREATE POLICY organisation_isolation ON {table}
  USING (organisation_id = current_organisation_id());
"""

APPEND_ONLY = """
CREATE TRIGGER append_only BEFORE UPDATE OR DELETE OR TRUNCATE ON decisions
  FOR EACH STATEMENT EXECUTE FUNCTION reject_change();
"""


def upgrade() -> None:
    op.execute(TABLES)
    for table in ("campaigns", "review_items", "decisions"):
        op.execute(PROTECTION.format(table=table))
    op.execute(APPEND_ONLY)


def downgrade() -> None:
    op.execute("DROP TABLE decisions, review_items, campaigns")
