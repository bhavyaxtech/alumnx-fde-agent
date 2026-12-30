"""Keep the same persistence contract locally and on hosted PostgreSQL."""
import json
import os
import sqlite3
from contextlib import contextmanager
from pathlib import Path

from fastapi import HTTPException

DATABASE_URL = os.getenv("DATABASE_URL", "")
SQLITE_PATH = os.getenv("SQLITE_PATH", str(Path(__file__).with_name("alumnx.sqlite")))


@contextmanager
def connection():
    if DATABASE_URL:
        import psycopg
        with psycopg.connect(DATABASE_URL) as conn:
            yield conn
    else:
        conn = sqlite3.connect(SQLITE_PATH, timeout=10)
        try:
            with conn:
                yield conn
        finally:
            conn.close()


def query(conn, statement, params=()):
    return conn.execute(statement.replace("?", "%s") if DATABASE_URL else statement, params)


def initialize():
    with connection() as conn:
        query(conn, """CREATE TABLE IF NOT EXISTS conversations (
            id TEXT PRIMARY KEY, owner TEXT NOT NULL, revision INTEGER NOT NULL, payload TEXT NOT NULL
        )""")
        query(conn, "CREATE INDEX IF NOT EXISTS conversation_owner ON conversations(owner)")


def get(owner, chat_id):
    with connection() as conn:
        row = query(conn, "SELECT revision, payload FROM conversations WHERE owner=? AND id=?",
                    (owner, chat_id)).fetchone()
    if row is None:
        raise HTTPException(404, "Conversation not found.")
    return row[0], json.loads(row[1])


def list_chats(owner=None):
    with connection() as conn:
        rows = query(conn, "SELECT payload FROM conversations WHERE owner=?", (owner,)).fetchall() if owner else query(
            conn, "SELECT payload FROM conversations").fetchall()
    return sorted((json.loads(row[0]) for row in rows), key=lambda chat: chat["updated"], reverse=True)


def create(owner, chat):
    with connection() as conn:
        query(conn, "INSERT INTO conversations VALUES (?, ?, 0, ?)",
              (chat["id"], owner, json.dumps(chat)))


def save(owner, chat, revision):
    with connection() as conn:
        change = query(conn, "UPDATE conversations SET payload=?, revision=revision+1 WHERE owner=? AND id=? AND revision=?",
                       (json.dumps(chat), owner, chat["id"], revision))
        if change.rowcount != 1:
            raise HTTPException(409, "This chat changed elsewhere. Reload it and try again.")
