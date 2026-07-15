# Copyright (c) 2026 Varun Pratap Bhardwaj / Qualixar
# Licensed under AGPL-3.0-or-later - see LICENSE file
# Part of SuperLocalMemory V3 | https://qualixar.com | https://varunpratap.com

"""M018 — trust-gated merge columns on atomic_facts (memory.db, deferred).

Adds four columns needed by the belief-update framework alignment
(reference_diag/full_framework_detailed.puml):

    source_agent_id           TEXT    NOT NULL DEFAULT ''
    pending_corroboration     INTEGER NOT NULL DEFAULT 0
    corroboration_agents_json TEXT    NOT NULL DEFAULT '[]'
    intent_flagged            INTEGER NOT NULL DEFAULT 0

``source_agent_id`` records which agent asserted a fact, so per-source trust
(tau(s)) can be looked up at merge time and independent multi-source
corroboration can be detected on first mention. ``pending_corroboration``
marks a fact as quarantined (untrusted merge, or awaiting a second source on
Add). ``corroboration_agents_json`` is the JSON list of distinct agent_ids
that have corroborated the attribute. ``intent_flagged`` marks a fact whose
content was classified as query/directive rather than assertion — still
stored (never silently dropped, see store_pipeline's v3.3.21 invariant) but
forced through quarantine regardless of source trust.

Deferred like M011/M013/M015/M016 because ``atomic_facts`` is bootstrapped
at engine init, not at migration time (``apply_all`` runs before engine
init on daemon startup and would hit "no such table").

Applied via a conditional apply(conn), like M016, rather than static DDL:
SQLite has no ``ADD COLUMN IF NOT EXISTS``, and a static ALTER fails both on
a fresh install (columns already exist — schema.py's create_all_tables bakes
them into the base CREATE TABLE) and would otherwise need to run before the
column exists on an upgrading DB. apply() checks each column individually so
it's idempotent regardless of which case it's running against.

Author: Varun Pratap Bhardwaj / Qualixar
"""

from __future__ import annotations

import sqlite3

NAME = "M018_trust_gated_merge"
DB_TARGET = "memory"

_COLUMNS = {
    "source_agent_id": "TEXT NOT NULL DEFAULT ''",
    "pending_corroboration": "INTEGER NOT NULL DEFAULT 0",
    "corroboration_agents_json": "TEXT NOT NULL DEFAULT '[]'",
    "intent_flagged": "INTEGER NOT NULL DEFAULT 0",
}

# Retained for the migration log's drift hash and as documentation of intent.
# apply() below is the authoritative, idempotent executor.
DDL = ";".join(
    [f"ALTER TABLE atomic_facts ADD COLUMN {col} {ddl_type}" for col, ddl_type in _COLUMNS.items()]
    + [
        "CREATE INDEX IF NOT EXISTS idx_facts_pending_corroboration "
        "ON atomic_facts(profile_id, pending_corroboration)",
    ],
)


def apply(conn: sqlite3.Connection) -> None:
    """Idempotently add the four trust-gated-merge columns + index.

    Skips if atomic_facts doesn't exist yet (deferred boot ordering); adds
    each column only if missing; creates the index with IF NOT EXISTS. Safe
    on fresh installs (columns already present from schema.py), upgrades
    (columns missing), and partial/repeat applies.
    """
    exists = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='atomic_facts'"
    ).fetchone()
    if not exists:
        return
    cols = {r[1] for r in conn.execute("PRAGMA table_info(atomic_facts)").fetchall()}
    for col, ddl_type in _COLUMNS.items():
        if col not in cols:
            conn.execute(f"ALTER TABLE atomic_facts ADD COLUMN {col} {ddl_type}")
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_facts_pending_corroboration "
        "ON atomic_facts(profile_id, pending_corroboration)"
    )


def verify(conn: sqlite3.Connection) -> bool:
    """Applied when atomic_facts has all four columns and the new index."""
    info = conn.execute("PRAGMA table_info(atomic_facts)").fetchall()
    if not info:
        return True  # table absent — nothing to verify (shouldn't happen; deferred)
    cols = {r[1] for r in info}
    required = {
        "source_agent_id", "pending_corroboration",
        "corroboration_agents_json", "intent_flagged",
    }
    if not required.issubset(cols):
        return False
    idx = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='index' AND name=?",
        ("idx_facts_pending_corroboration",),
    ).fetchone()
    return idx is not None
