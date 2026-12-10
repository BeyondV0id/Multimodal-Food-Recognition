"""Open the local SQLite store with foreign keys enabled."""

import sqlite3
from pathlib import Path


def connect(path: Path | str = Path("data/app.db")) -> sqlite3.Connection:
    if str(path) != ":memory:":
        Path(path).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, timeout=10, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn
