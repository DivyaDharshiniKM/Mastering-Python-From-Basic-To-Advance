"""Database setup and connection helpers (SQLite)."""
import sqlite3

from flask import current_app, g
from werkzeug.security import generate_password_hash

STARTING_BALANCE = 12

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT UNIQUE NOT NULL,
    password_hash TEXT NOT NULL,
    full_name TEXT NOT NULL,
    email TEXT NOT NULL,
    department TEXT NOT NULL,
    role TEXT NOT NULL,                 -- 'employee' or 'manager'
    balance INTEGER NOT NULL,
    failed_attempts INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS photos (
    user_id INTEGER PRIMARY KEY REFERENCES users(id),
    mimetype TEXT NOT NULL,
    image BLOB NOT NULL
);
CREATE TABLE IF NOT EXISTS leave_requests (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id),
    from_date TEXT NOT NULL,            -- stored as YYYY-MM-DD
    to_date TEXT NOT NULL,
    reason TEXT NOT NULL,
    days INTEGER NOT NULL,              -- Sundays already excluded
    status TEXT NOT NULL DEFAULT 'Pending',
    leave_type TEXT NOT NULL DEFAULT 'Annual',
    manager_comment TEXT NOT NULL DEFAULT '',
    submitted_at TEXT NOT NULL DEFAULT (datetime('now')),
    decided_at TEXT
);
CREATE TABLE IF NOT EXISTS leave_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    leave_id INTEGER NOT NULL,
    actor_id INTEGER NOT NULL,
    action TEXT NOT NULL,
    details TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
"""

# The only built-in account. Employees create their own accounts.
MANAGER = ("manager", "manager123")


def get_db():
    """Return one database connection per request."""
    if "db" not in g:
        g.db = sqlite3.connect(current_app.config["DATABASE"])
        g.db.row_factory = sqlite3.Row  # access columns by name
    return g.db


def close_db(error=None):
    """Close the connection when the request ends."""
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db():
    """Create the tables and add the manager account if missing."""
    db = get_db()
    db.executescript(SCHEMA)
    existing = {row["name"] for row in db.execute("PRAGMA table_info(leave_requests)").fetchall()}
    migrations = {
        "leave_type": "ALTER TABLE leave_requests ADD COLUMN leave_type TEXT NOT NULL DEFAULT 'Annual'",
        "manager_comment": "ALTER TABLE leave_requests ADD COLUMN manager_comment TEXT NOT NULL DEFAULT ''",
        "submitted_at": "ALTER TABLE leave_requests ADD COLUMN submitted_at TEXT",
        "decided_at": "ALTER TABLE leave_requests ADD COLUMN decided_at TEXT",
    }
    for column, statement in migrations.items():
        if column not in existing:
            db.execute(statement)
    username, password = MANAGER
    create_user(db, username, password, "Manager", "", "Management", "manager")
    db.commit()


def create_user(db, username, password, full_name, email, department, role="employee"):
    """Insert a user with a hashed password; existing usernames are ignored."""
    db.execute(
        "INSERT OR IGNORE INTO users (username, password_hash, full_name, email, "
        "department, role, balance) VALUES (?, ?, ?, ?, ?, ?, ?)",
        (username, generate_password_hash(password), full_name, email,
         department, role, STARTING_BALANCE),
    )
