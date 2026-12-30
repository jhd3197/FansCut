-- The community's database (Cloudflare D1, which is SQLite).
CREATE TABLE IF NOT EXISTS cuts (
  id         TEXT PRIMARY KEY,            -- its place in the address: all-the-tides
  key        TEXT NOT NULL UNIQUE,        -- SHA-256 of the key its sharer's FansCut holds
  entry      TEXT NOT NULL,               -- what the list says about it (JSON)
  cut        TEXT NOT NULL,               -- the cut file (JSON): times, names, fingerprints
  live       INTEGER NOT NULL DEFAULT 1,  -- 0 = waits for a look (REVIEW = "on")
  updated_at TEXT NOT NULL
);
-- How many cuts an address sent today, to stop floods. `who` can't be turned back into the
-- address, and yesterday's rows are deleted.
CREATE TABLE IF NOT EXISTS sent (
  day TEXT NOT NULL,
  who TEXT NOT NULL,
  n   INTEGER NOT NULL,
  PRIMARY KEY (day, who)
);
