# Persistent state

SQLite uses WAL and foreign keys. Each successful command writes one runtime event inside the same transaction as its domain changes. The audit process appends a deterministic digest to its ordered event chain without storing request bodies.

The storage process creates a consistent SQLite backup and checks its integrity before atomically replacing `latest.snapshot`. Copy it outside the active volume before removing the volume. Restore to a separate database while the service is stopped, open the copy and run `PRAGMA integrity_check` before switching the configured path.

Schema initialization applies the root domain schema once. Ordered migration files are named by their intended application order and are applied under a write lock.

Read-only commands run on one pooled, `query_only` connection per thread and database, so repeated bounded queries do not reopen the WAL store each time; each read still records its ordered audit event in a separate write transaction. Mutating commands always take a fresh write transaction.

`session_invites` keeps one row per physical invitation, so a person receiving two copies of the same-session note has two rows; the follow-up statistics reconcile reading per recipient rather than per row. A read later than the session's `read_deadline` is kept as a late read and never counted as an unread person. `callback_orders` snapshots the reconciled counts at opening and stores the dialable, unread-and-not-checked-in recipients as candidate rows; the actual dial is decided against the current check-in state at dial time and is recorded once on the order.
