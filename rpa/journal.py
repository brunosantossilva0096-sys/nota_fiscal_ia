"""Registro persistente antes do envio: uma falha não autoriza emitir de novo."""
import sqlite3
from datetime import datetime, timezone
from pathlib import Path


class Journal:
    def __init__(self, path: Path):
        self.db = sqlite3.connect(path, timeout=10)
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("""CREATE TABLE IF NOT EXISTS invoices (
            invoice_key TEXT PRIMARY KEY, reference TEXT NOT NULL,
            status TEXT NOT NULL, updated TEXT NOT NULL, screenshot TEXT NOT NULL DEFAULT ''
        )""")
        self.db.commit()

    def claim(self, key: str, reference: str) -> str | None:
        """Reserva atômica. Só falhas comprovadamente anteriores ao envio são repetíveis."""
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            row = self.db.execute("SELECT status FROM invoices WHERE invoice_key=?", (key,)).fetchone()
            if row and row[0] != "failed_before_submit":
                return row[0]
            self.db.execute("""INSERT INTO invoices(invoice_key,reference,status,updated)
                VALUES(?,?,?,?) ON CONFLICT(invoice_key) DO UPDATE SET
                status=excluded.status, updated=excluded.updated""",
                (key, reference, "running", self.now()))
        return None

    @staticmethod
    def now():
        return datetime.now(timezone.utc).isoformat()

    def update(self, key: str, status: str, screenshot: str = ""):
        with self.db:
            self.db.execute("UPDATE invoices SET status=?,updated=?,screenshot=? WHERE invoice_key=?",
                            (status, self.now(), screenshot, key))

    def close(self):
        self.db.close()
