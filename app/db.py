import os
import sqlite3

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(BASE_DIR, "..", "pokedex.db")


def get_conn():
    """New connection per request. SQLite needs foreign keys switched on every time."""
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db():
    """Build the database from PokeAPI CSVs on first run."""
    if not os.path.exists(DB_PATH):
        import import_data
        import_data.build()
