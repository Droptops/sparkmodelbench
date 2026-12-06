-- SPDX-License-Identifier: AGPL-3.0-only
-- Run in a dedicated Neon development branch/database first.
CREATE SCHEMA IF NOT EXISTS sparkmodelbench;
CREATE TABLE IF NOT EXISTS sparkmodelbench.snapshots (
    sha256 text PRIMARY KEY CHECK (sha256 ~ '^[0-9a-f]{64}$'),
    metadata jsonb NOT NULL,
    imported_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS sparkmodelbench.runs (
    snapshot_sha text NOT NULL REFERENCES sparkmodelbench.snapshots(sha256),
    position integer NOT NULL CHECK (position >= 0),
    payload jsonb NOT NULL,
    id text GENERATED ALWAYS AS (payload->>'id') STORED NOT NULL,
    model_family text GENERATED ALWAYS AS (payload->>'model_family') STORED NOT NULL,
    tp_tier text GENERATED ALWAYS AS (payload->>'tp_tier') STORED NOT NULL,
    engine_display text GENERATED ALWAYS AS (payload->>'engine_display') STORED NOT NULL,
    is_current_best boolean GENERATED ALWAYS AS ((payload->>'is_current_best')::boolean) STORED NOT NULL,
    PRIMARY KEY (snapshot_sha, id),
    UNIQUE (snapshot_sha, position)
);
CREATE INDEX IF NOT EXISTS runs_filter_engine ON sparkmodelbench.runs
    (snapshot_sha, model_family, tp_tier, is_current_best, engine_display);
CREATE TABLE IF NOT EXISTS sparkmodelbench.current_snapshot (
    singleton boolean PRIMARY KEY DEFAULT true CHECK (singleton),
    snapshot_sha text NOT NULL REFERENCES sparkmodelbench.snapshots(sha256)
);
