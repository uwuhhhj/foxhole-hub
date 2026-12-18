"""Split administrator privileges and establish the new stock baseline."""

from alembic import op

revision = "018"
down_revision = "017"


def upgrade():
    op.execute("""
        LOCK TABLE accounts IN EXCLUSIVE MODE;
        DO $$ BEGIN
            IF EXISTS (SELECT 1 FROM accounts) AND NOT EXISTS (
                SELECT 1 FROM accounts WHERE role='admin' AND disabled_at IS NULL
            ) THEN
                RAISE EXCEPTION 'No enabled legacy administrator; verify accounts before upgrade';
            END IF;
        END $$;
        ALTER TABLE accounts DROP CONSTRAINT accounts_role_check,
            ADD CONSTRAINT accounts_role_check CHECK(role IN ('member','admin','super_admin'));
        DELETE FROM sessions WHERE account_id IN (SELECT id FROM accounts WHERE role='admin');
        UPDATE devices SET revoked_at=now() WHERE revoked_at IS NULL AND account_id IN
            (SELECT id FROM accounts WHERE role='admin');
        UPDATE accounts SET role='super_admin' WHERE role='admin';
        ALTER TABLE account_events ADD COLUMN previous_role text, ADD COLUMN target_role text;
        CREATE FUNCTION capture_account_role() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            SELECT role INTO NEW.target_role FROM accounts WHERE id=NEW.target;
            NEW.previous_role := coalesce(NEW.previous_role, NEW.target_role);
            RETURN NEW;
        END $$;
        CREATE TRIGGER capture_account_role BEFORE INSERT ON account_events
            FOR EACH ROW EXECUTE FUNCTION capture_account_role();

        SELECT pg_advisory_xact_lock(4207001);
        WITH cur AS (
            SELECT item_key(r->>'name') AS item,sum((r->>'qty')::bigint) AS qty
            FROM warehouses w JOIN locations l ON l.id=w.location_id,
                jsonb_array_elements(w.sections) s,jsonb_array_elements(s->'rows') r
            WHERE w.status IN ('active','paused') AND l.tier IN ('前线','中转','后勤') GROUP BY 1
        ), last AS (SELECT DISTINCT ON (item) item,qty FROM stock_history ORDER BY item,at DESC)
        INSERT INTO stock_history(item,at,qty)
        SELECT item,statement_timestamp(),coalesce(cur.qty,0) FROM cur FULL JOIN last USING(item)
        WHERE coalesce(cur.qty,0)<>coalesce(last.qty,0);
    """)


def downgrade():
    # Never promote restricted administrators or discard audit snapshots on rollback.
    op.execute("""
        DO $$ BEGIN
            IF EXISTS (SELECT 1 FROM accounts WHERE role='admin') OR
               EXISTS (SELECT 1 FROM account_events WHERE target_role IS NOT NULL) THEN
                RAISE EXCEPTION 'Restore a verified pre-upgrade backup';
            END IF;
        END $$;
        DROP TRIGGER capture_account_role ON account_events;
        DROP FUNCTION capture_account_role();
        ALTER TABLE account_events DROP COLUMN previous_role, DROP COLUMN target_role;
        UPDATE accounts SET role='admin' WHERE role='super_admin';
        ALTER TABLE accounts DROP CONSTRAINT accounts_role_check,
            ADD CONSTRAINT accounts_role_check CHECK(role IN ('member','admin'));
    """)
