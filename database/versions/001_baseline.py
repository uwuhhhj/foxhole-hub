"""Single regiment. Keep legacy entity IDs and ordered inventory rows."""

from alembic import op

revision = "001"
down_revision = None


def upgrade():
    op.execute("""
 CREATE TABLE members(id text PRIMARY KEY, name text NOT NULL, legacy jsonb);
 CREATE TABLE accounts(
 id uuid PRIMARY KEY DEFAULT gen_random_uuid(),username text UNIQUE NOT NULL,
 pwd_hash text NOT NULL, game_name text NOT NULL, role text NOT NULL DEFAULT 'member' CHECK(role IN ('admin','member')),
 member_id text UNIQUE REFERENCES members(id), failed_attempts int NOT NULL DEFAULT 0,
 locked_until timestamptz, created_at timestamptz NOT NULL DEFAULT now(), last_login timestamptz);
 CREATE TABLE sessions(digest text PRIMARY KEY, account_id uuid NOT NULL REFERENCES accounts(id), expires timestamptz NOT NULL);
 CREATE TABLE locations(id text PRIMARY KEY,region text NOT NULL,town text NOT NULL,structure text NOT NULL,legacy jsonb);
 CREATE UNIQUE INDEX location_identity ON locations(lower(region),lower(town),lower(structure));
 CREATE TABLE warehouses(id text PRIMARY KEY,location_id text NOT NULL REFERENCES locations(id),
 name text NOT NULL, access text NOT NULL, note text NOT NULL DEFAULT '', status text NOT NULL DEFAULT 'active'
 CHECK(status IN ('active','paused','archived','deleted')), version bigint NOT NULL DEFAULT 1,
 observed_at timestamptz, sections jsonb NOT NULL CHECK(jsonb_typeof(sections)='array'),legacy jsonb);
 CREATE UNIQUE INDEX warehouse_identity ON warehouses(location_id,lower(name));
 CREATE TABLE events(id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,actor uuid NOT NULL REFERENCES accounts(id),
 warehouse_id text NOT NULL REFERENCES warehouses(id),action text NOT NULL,version bigint NOT NULL,
 at timestamptz NOT NULL DEFAULT now(),snapshot jsonb NOT NULL,UNIQUE(warehouse_id,version));
 CREATE TABLE legacy_imports(source_hash text PRIMARY KEY, imported_at timestamptz DEFAULT now(), original jsonb NOT NULL);
 """)


def downgrade():
    raise RuntimeError("Restore a verified backup instead of dropping inventory")
