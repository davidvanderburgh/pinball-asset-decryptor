-- PAD-1794: machines' own crash reports.  Run ONCE on the live database, then deploy:
--   npx wrangler d1 execute pad-donations --remote --file migrate_pad1794.sql
--   npx wrangler deploy
-- Only CREATE ... IF NOT EXISTS, so a second run is harmless.
-- PAD-1794: a machine's own crash reports (worker.js "a machine's own crash
-- reports").  machine is the SHA-256 of the card's key (32 hex), never the
-- key; maker is the id of the mode's maker when the owner shares with them.
-- One record is stored once (the unique index).  Rows go after 30 days.
CREATE TABLE IF NOT EXISTS machine_reports (
  id       TEXT    PRIMARY KEY,
  machine  TEXT    NOT NULL,
  maker    TEXT    NOT NULL DEFAULT '',
  kind     TEXT    NOT NULL,
  at       INTEGER NOT NULL,
  name     TEXT    NOT NULL DEFAULT '',
  game     TEXT    NOT NULL DEFAULT '',
  mode     TEXT    NOT NULL DEFAULT '',
  body     TEXT    NOT NULL DEFAULT '',
  received INTEGER NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS machine_reports_one ON machine_reports (machine, kind, at, name);
CREATE INDEX IF NOT EXISTS machine_reports_maker ON machine_reports (maker, received);
CREATE INDEX IF NOT EXISTS machine_reports_received ON machine_reports (received);
-- each post, for the per-card and per-address hourly limits; older rows go
CREATE TABLE IF NOT EXISTS machine_log (
  machine TEXT    NOT NULL,
  ip_hash TEXT    NOT NULL,
  at      INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS machine_log_m ON machine_log (machine, at);
CREATE INDEX IF NOT EXISTS machine_log_ip ON machine_log (ip_hash, at);
