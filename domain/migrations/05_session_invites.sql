-- 集合场次、每人多张的同场邀请与签到，及各自的不可变修订证据。
CREATE TABLE trial_sessions (
    code TEXT PRIMARY KEY NOT NULL
        CHECK (length(code) BETWEEN 1 AND 60),
    revision INTEGER NOT NULL DEFAULT 1
        CHECK (revision >= 1),
    withdrawn INTEGER NOT NULL DEFAULT 0
        CHECK (withdrawn IN (0, 1)),
    read_deadline INTEGER NOT NULL CHECK (read_deadline BETWEEN 0 AND 1000000),
    starts INTEGER NOT NULL CHECK (starts BETWEEN 0 AND 1000000),
    assembly TEXT NOT NULL CHECK (length(assembly) BETWEEN 1 AND 500)
);
CREATE INDEX trial_sessions_lookup
    ON trial_sessions (withdrawn, code);
CREATE TABLE trial_sessions_revisions (
    code TEXT NOT NULL
        REFERENCES trial_sessions(code),
    revision INTEGER NOT NULL CHECK (revision >= 1),
    actor_role TEXT NOT NULL
        CHECK (actor_role IN ('admin','operator','viewer')),
    action TEXT NOT NULL
        CHECK (action IN ('registered', 'revised', 'withdrawn')),
    snapshot TEXT NOT NULL,
    recorded_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (code, revision)
);
CREATE TRIGGER trial_sessions_revision_increments
BEFORE UPDATE ON trial_sessions
FOR EACH ROW
WHEN NEW.revision <> OLD.revision + 1 OR NEW.code <> OLD.code
BEGIN
    SELECT RAISE(ABORT, 'invalid revision step');
END;
CREATE TRIGGER trial_sessions_no_restore_on_update
BEFORE UPDATE ON trial_sessions
FOR EACH ROW
WHEN OLD.withdrawn = 1
BEGIN
    SELECT RAISE(ABORT, 'withdrawn references are read-only');
END;

CREATE TABLE session_invites (
    code TEXT PRIMARY KEY NOT NULL
        CHECK (length(code) BETWEEN 1 AND 60),
    revision INTEGER NOT NULL DEFAULT 1
        CHECK (revision >= 1),
    withdrawn INTEGER NOT NULL DEFAULT 0
        CHECK (withdrawn IN (0, 1)),
    session TEXT NOT NULL REFERENCES trial_sessions(code)
        CHECK (length(session) BETWEEN 1 AND 500),
    recipient TEXT NOT NULL CHECK (length(recipient) BETWEEN 1 AND 500),
    copy_no INTEGER NOT NULL CHECK (copy_no BETWEEN 1 AND 10),
    read_at INTEGER NOT NULL CHECK (read_at BETWEEN 0 AND 1000000),
    source TEXT NOT NULL CHECK (length(source) BETWEEN 1 AND 500),
    UNIQUE (session, recipient, copy_no)
);
CREATE INDEX session_invites_session_lookup
    ON session_invites (session, withdrawn, recipient, copy_no);
CREATE INDEX session_invites_read_lookup
    ON session_invites (session, withdrawn, read_at);
CREATE TABLE session_invites_revisions (
    code TEXT NOT NULL
        REFERENCES session_invites(code),
    revision INTEGER NOT NULL CHECK (revision >= 1),
    actor_role TEXT NOT NULL
        CHECK (actor_role IN ('admin','operator','viewer')),
    action TEXT NOT NULL
        CHECK (action IN ('registered', 'revised', 'withdrawn')),
    snapshot TEXT NOT NULL,
    recorded_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (code, revision)
);
CREATE TRIGGER session_invites_revision_increments
BEFORE UPDATE ON session_invites
FOR EACH ROW
WHEN NEW.revision <> OLD.revision + 1 OR NEW.code <> OLD.code
BEGIN
    SELECT RAISE(ABORT, 'invalid revision step');
END;
CREATE TRIGGER session_invites_no_restore_on_update
BEFORE UPDATE ON session_invites
FOR EACH ROW
WHEN OLD.withdrawn = 1
BEGIN
    SELECT RAISE(ABORT, 'withdrawn references are read-only');
END;

CREATE TABLE session_checkins (
    code TEXT PRIMARY KEY NOT NULL
        CHECK (length(code) BETWEEN 1 AND 60),
    revision INTEGER NOT NULL DEFAULT 1
        CHECK (revision >= 1),
    withdrawn INTEGER NOT NULL DEFAULT 0
        CHECK (withdrawn IN (0, 1)),
    session TEXT NOT NULL REFERENCES trial_sessions(code)
        CHECK (length(session) BETWEEN 1 AND 500),
    recipient TEXT NOT NULL CHECK (length(recipient) BETWEEN 1 AND 500),
    checkin_at INTEGER NOT NULL CHECK (checkin_at BETWEEN 0 AND 1000000),
    note TEXT NOT NULL CHECK (length(note) BETWEEN 1 AND 500),
    state TEXT NOT NULL CHECK (state IN ('checked_in', 'withdrawn')),
    UNIQUE (session, recipient)
);
CREATE INDEX session_checkins_lookup
    ON session_checkins (session, withdrawn, recipient);
CREATE TABLE session_checkins_revisions (
    code TEXT NOT NULL
        REFERENCES session_checkins(code),
    revision INTEGER NOT NULL CHECK (revision >= 1),
    actor_role TEXT NOT NULL
        CHECK (actor_role IN ('admin','operator','viewer')),
    action TEXT NOT NULL
        CHECK (action IN ('registered', 'revised', 'withdrawn')),
    snapshot TEXT NOT NULL,
    recorded_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (code, revision)
);
CREATE TRIGGER session_checkins_revision_increments
BEFORE UPDATE ON session_checkins
FOR EACH ROW
WHEN NEW.revision <> OLD.revision + 1 OR NEW.code <> OLD.code
BEGIN
    SELECT RAISE(ABORT, 'invalid revision step');
END;
CREATE TRIGGER session_checkins_no_restore_on_update
BEFORE UPDATE ON session_checkins
FOR EACH ROW
WHEN OLD.withdrawn = 1
BEGIN
    SELECT RAISE(ABORT, 'withdrawn references are read-only');
END;
