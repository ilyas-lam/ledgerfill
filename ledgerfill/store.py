"""The SQL part. All data sits in SQLite; the queries live in the `sql` folder."""
from __future__ import annotations

import sqlite3
from pathlib import Path

import pandas as pd

from .model import CORRECTION_WEIGHT, AccountModel

SQL = Path(__file__).resolve().parent.parent / "sql"


class Store:
    def __init__(self, path: str = ":memory:"):
        # The app gives each visitor their own Store, so no connection is shared.
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.execute("PRAGMA foreign_keys = ON")
        self.db.executescript((SQL / "schema.sql").read_text(encoding="utf-8"))

    def read(self, query: str, **values) -> pd.DataFrame:
        return pd.read_sql_query(query, self.db, params=values)

    def add_file(self, name: str, digest: str, rows: pd.DataFrame) -> int:
        """Save a ledger. Uploading the same file again returns the saved one."""
        found = self.db.execute("SELECT id FROM files WHERE hash = ?", (digest,)).fetchone()
        if found:
            return found[0]
        with self.db:
            file_id = self.db.execute("INSERT INTO files (name, hash) VALUES (?, ?)", (name, digest)).lastrowid
            self.db.executemany(
                "INSERT INTO entries (file_id, row_number, entry_date, supplier, description, amount, account, source) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                [(file_id, int(r.row_number), r.date, r.supplier, r.description, r.amount, r.account,
                  "file" if r.account else None) for r in rows.itertuples()])
        return file_id

    def entries(self, file_id: int) -> pd.DataFrame:
        rows = self.read("SELECT * FROM entries WHERE file_id = :file_id ORDER BY row_number", file_id=file_id).set_index("id")
        texts = ["entry_date", "account", "source", "suggestion", "reason"]
        rows[texts] = rows[texts].astype(object).where(rows[texts].notna(), None)
        return rows

    def training_rows(self) -> pd.DataFrame:
        rows = self.read("SELECT * FROM training_rows ORDER BY id").set_index("id")
        rows["weight"] = rows["source"].map({"file": 1, "person": CORRECTION_WEIGHT})
        return rows

    def fill(self, file_id: int, limit: float) -> dict[str, int]:
        """Learn from every row coded by people, then fill this file's blanks."""
        model = AccountModel().fit(self.training_rows())
        with self.db:
            self.db.execute("UPDATE entries SET account = NULL, source = NULL, suggestion = NULL, confidence = NULL, "
                            "reason = NULL WHERE file_id = ? AND (source = 'model' OR source IS NULL)", (file_id,))
            blanks = self.read("SELECT id, supplier, description, amount FROM entries "
                               "WHERE file_id = :file_id AND account IS NULL AND amount IS NOT NULL", file_id=file_id).set_index("id")
            if len(blanks):
                found = model.predict(blanks)
                found["reason"] = model.explain(blanks, found["account"])
                sure = found["confidence"] >= limit
                self.db.executemany(
                    "UPDATE entries SET suggestion = ?, confidence = ?, reason = ?, account = ?, source = ? WHERE id = ?",
                    [(r.account, float(r.confidence), r.reason if r.confidence > 0 else "new supplier, no known words",
                      r.account if ok else None, "model" if ok else None, int(i))
                     for (i, r), ok in zip(found.iterrows(), sure)])
        return self.counts(file_id)

    def correct(self, entry_id: int, account: str) -> None:
        account = str(account).strip()
        if not account:
            raise ValueError("Choose an account")
        with self.db:
            self.db.execute("UPDATE entries SET account = ?, source = 'person' WHERE id = ?", (account, int(entry_id)))

    def counts(self, file_id: int) -> dict[str, int]:
        found = dict(self.db.execute("SELECT COALESCE(source, 'blank'), COUNT(*) FROM entries WHERE file_id = ? "
                                     "GROUP BY source", (file_id,)).fetchall())
        return {key: found.get(key, 0) for key in ("file", "model", "person", "blank")}


def reports() -> dict[str, str]:
    """Report title -> SQL text."""
    return {p.stem.split("_", 1)[1].replace("_", " ").capitalize(): p.read_text(encoding="utf-8")
            for p in sorted((SQL / "reports").glob("*.sql"))}
