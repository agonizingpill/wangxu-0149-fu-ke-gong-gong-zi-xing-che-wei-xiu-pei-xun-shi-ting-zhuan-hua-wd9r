-- 回访单：以按人对账后的实际未读数为准，拨号只在仍未读且未签到的人里选定。
CREATE TABLE callback_orders (
    code TEXT PRIMARY KEY NOT NULL
        CHECK (length(code) BETWEEN 1 AND 60),
    revision INTEGER NOT NULL DEFAULT 1
        CHECK (revision >= 1),
    withdrawn INTEGER NOT NULL DEFAULT 0
        CHECK (withdrawn IN (0, 1)),
    session TEXT NOT NULL REFERENCES trial_sessions(code)
        CHECK (length(session) BETWEEN 1 AND 500),
    recipients INTEGER NOT NULL CHECK (recipients BETWEEN 0 AND 1000000),
    invite_rows INTEGER NOT NULL CHECK (invite_rows BETWEEN 0 AND 1000000),
    stale_unread_rows INTEGER NOT NULL CHECK (stale_unread_rows BETWEEN 0 AND 1000000),
    unread_people INTEGER NOT NULL CHECK (unread_people BETWEEN 0 AND 1000000),
    pending_recipient TEXT CHECK (pending_recipient IS NULL OR length(pending_recipient) BETWEEN 1 AND 500),
    called_recipient TEXT CHECK (called_recipient IS NULL OR length(called_recipient) BETWEEN 1 AND 500),
    called_at INTEGER CHECK (called_at IS NULL OR called_at BETWEEN 0 AND 1000000),
    call_state TEXT NOT NULL DEFAULT 'pending'
        CHECK (call_state IN ('pending', 'called', 'nobody_to_call'))
);
CREATE INDEX callback_orders_session_lookup
    ON callback_orders (session, withdrawn, code);
-- 开单时登记的未读且未签到者，记录其紧急程度与可捎带新地点的同行人数。
CREATE TABLE callback_order_candidates (
    order_code TEXT NOT NULL REFERENCES callback_orders(code),
    recipient TEXT NOT NULL CHECK (length(recipient) BETWEEN 1 AND 500),
    urgent INTEGER NOT NULL CHECK (urgent IN (0, 1)),
    relay_size INTEGER NOT NULL CHECK (relay_size BETWEEN 0 AND 100),
    PRIMARY KEY (order_code, recipient)
);
CREATE INDEX callback_order_candidates_lookup
    ON callback_order_candidates (order_code, urgent DESC, relay_size DESC, recipient);
CREATE TABLE callback_orders_revisions (
    code TEXT NOT NULL
        REFERENCES callback_orders(code),
    revision INTEGER NOT NULL CHECK (revision >= 1),
    actor_role TEXT NOT NULL
        CHECK (actor_role IN ('admin','operator','viewer')),
    action TEXT NOT NULL
        CHECK (action IN ('registered', 'called', 'withdrawn')),
    snapshot TEXT NOT NULL,
    recorded_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (code, revision)
);
CREATE TRIGGER callback_orders_revision_increments
BEFORE UPDATE ON callback_orders
FOR EACH ROW
WHEN NEW.revision <> OLD.revision + 1 OR NEW.code <> OLD.code
BEGIN
    SELECT RAISE(ABORT, 'invalid revision step');
END;
CREATE TRIGGER callback_orders_no_restore_on_update
BEFORE UPDATE ON callback_orders
FOR EACH ROW
WHEN OLD.withdrawn = 1
BEGIN
    SELECT RAISE(ABORT, 'withdrawn references are read-only');
END;
