-- The donations table (PAD-754).  One row per donation a user reported.
-- `usd` is the amount converted when it was reported and never changes;
-- `held` keeps a big entry out of the total until David approves it;
-- `removed` hides a row from the total without losing it; `ip_hash` (a
-- salted hash of the sender's address, for the five-an-hour limit) is
-- blanked once the row is an hour old.
CREATE TABLE IF NOT EXISTS donations (
  id          TEXT PRIMARY KEY,
  at          INTEGER NOT NULL,
  amount      REAL    NOT NULL,
  currency    TEXT    NOT NULL,
  usd         REAL    NOT NULL,
  shelter     TEXT    NOT NULL DEFAULT '',
  country     TEXT    NOT NULL DEFAULT '',
  region      TEXT    NOT NULL DEFAULT '',
  name        TEXT    NOT NULL DEFAULT '',
  show_name   INTEGER NOT NULL DEFAULT 0,
  app_version TEXT    NOT NULL DEFAULT '',
  ip_hash     TEXT    NOT NULL DEFAULT '',
  edit_token  TEXT    NOT NULL DEFAULT '',
  held        INTEGER NOT NULL DEFAULT 0,
  removed     INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS donations_at ON donations (at);
CREATE INDEX IF NOT EXISTS donations_ip ON donations (ip_hash, at);

-- Problem reports (PAD-780).  One row per Report a problem the app sent:
-- the record as the user saw it before sending, a shrunk picture if they
-- added one, and the name they typed (optional; never an address).  Once
-- David's tracker takes it (/taken) everything they wrote is blanked and
-- the row is only a `state`: filed, then released (with the version and
-- David's message) or closed, which the app that sent it reads back to
-- tell the user; an answered row is dropped after 90 days.  `ip_hash` is
-- for the five-an-hour limit and is blanked after an hour, as above.
CREATE TABLE IF NOT EXISTS reports (
  id           TEXT PRIMARY KEY,
  at           INTEGER NOT NULL,
  app_version  TEXT    NOT NULL DEFAULT '',
  platform     TEXT    NOT NULL DEFAULT '',
  title        TEXT    NOT NULL DEFAULT '',
  body         TEXT    NOT NULL DEFAULT '',
  name         TEXT    NOT NULL DEFAULT '',
  picture_type TEXT    NOT NULL DEFAULT '',
  picture      TEXT    NOT NULL DEFAULT '',
  ip_hash      TEXT    NOT NULL DEFAULT '',
  state        TEXT    NOT NULL DEFAULT 'received',
  version      TEXT    NOT NULL DEFAULT '',
  message      TEXT    NOT NULL DEFAULT '',
  answered_at  INTEGER NOT NULL DEFAULT 0,
  -- PAD-914, the app's board: the column the tracker last put it in, its
  -- ticket, how far through the work (-1: not said), when that was, when
  -- the app last asked, and the app's anonymous id until /taken.  A
  -- database made before these is brought up with migrate_pad914.sql.
  stage        TEXT    NOT NULL DEFAULT '',
  ticket       TEXT    NOT NULL DEFAULT '',
  progress     INTEGER NOT NULL DEFAULT -1,
  stage_at     INTEGER NOT NULL DEFAULT 0,
  seen_at      INTEGER NOT NULL DEFAULT 0,
  install      TEXT    NOT NULL DEFAULT '',
  -- PAD-972, a question for the reporter and their answer: the question's
  -- words and when it was pushed (the stage "question"), and the answer
  -- the app sent (words, files as a JSON list of {name, type, b64}) until
  -- the tracker takes it (reply_pending 1 until then; reply_at stays).  A
  -- database made before these is brought up with migrate_pad972.sql.
  question      TEXT    NOT NULL DEFAULT '',
  question_at   INTEGER NOT NULL DEFAULT 0,
  reply         TEXT    NOT NULL DEFAULT '',
  reply_files   TEXT    NOT NULL DEFAULT '[]',
  reply_at      INTEGER NOT NULL DEFAULT 0,
  reply_pending INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS reports_at ON reports (at);
CREATE INDEX IF NOT EXISTS reports_ip ON reports (ip_hash, at);

-- PAD-972: when each answer came, by the same salted address hash, so an
-- answer counts toward the reports' five an hour.  Rows older than the
-- hour are deleted as each new answer comes.
CREATE TABLE IF NOT EXISTS reply_log (
  ip_hash TEXT    NOT NULL,
  at      INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS reply_log_ip ON reply_log (ip_hash, at);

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
