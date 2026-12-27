-- One row per uploaded file. The hash stops the same file being counted twice.
CREATE TABLE IF NOT EXISTS files (
    id        INTEGER PRIMARY KEY,
    name      TEXT NOT NULL,
    hash      TEXT NOT NULL UNIQUE,
    added_at  TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

-- One row per ledger line. `source` says who chose the account:
--   file   = already in the Excel file      model  = filled by the model
--   person = corrected or chosen by hand    NULL   = still blank
CREATE TABLE IF NOT EXISTS entries (
    id          INTEGER PRIMARY KEY,
    file_id     INTEGER NOT NULL REFERENCES files(id) ON DELETE CASCADE,
    row_number  INTEGER NOT NULL,
    entry_date  TEXT,
    supplier    TEXT NOT NULL,
    description TEXT NOT NULL,
    amount      REAL,
    account     TEXT,
    source      TEXT CHECK (source IN ('file', 'model', 'person')),
    suggestion  TEXT,
    confidence  REAL,
    reason      TEXT,
    UNIQUE (file_id, row_number),
    CHECK ((account IS NULL) = (source IS NULL))
);

CREATE INDEX IF NOT EXISTS entries_by_supplier ON entries (supplier);

-- What the model learns from: people's choices only, never its own guesses.
CREATE VIEW IF NOT EXISTS training_rows AS
SELECT id, supplier, description, amount, account, source
FROM entries
WHERE source IN ('file', 'person') AND amount IS NOT NULL;
