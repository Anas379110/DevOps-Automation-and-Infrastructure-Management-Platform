import json
import sqlite3
import threading
import time


class Store:
    def __init__(self, path=":memory:"):
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.lock = threading.Lock()
        with self.lock:
            self.db.executescript("""
            CREATE TABLE IF NOT EXISTS resources(name TEXT PRIMARY KEY, body TEXT NOT NULL, version INTEGER NOT NULL, updated REAL NOT NULL);
            CREATE TABLE IF NOT EXISTS history(id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL NOT NULL, kind TEXT NOT NULL, body TEXT NOT NULL);
            """)

    def current(self) -> dict:
        with self.lock:
            rows = self.db.execute("SELECT name, body FROM resources").fetchall()
        return {n: json.loads(b) for n, b in rows}

    def versions(self) -> dict:
        with self.lock:
            return dict(self.db.execute("SELECT name, version FROM resources").fetchall())

    def put(self, r: dict):
        with self.lock:
            row = self.db.execute("SELECT version FROM resources WHERE name=?", (r["name"],)).fetchone()
            v = (row[0] + 1) if row else 1
            self.db.execute("REPLACE INTO resources VALUES(?,?,?,?)", (r["name"], json.dumps(r), v, time.time()))
            self.db.commit()

    def delete(self, name: str):
        with self.lock:
            self.db.execute("DELETE FROM resources WHERE name=?", (name,))
            self.db.commit()

    def record(self, kind: str, body: dict):
        with self.lock:
            self.db.execute("INSERT INTO history(ts,kind,body) VALUES(?,?,?)", (time.time(), kind, json.dumps(body)))
            self.db.commit()

    def history(self, limit=20) -> list:
        with self.lock:
            rows = self.db.execute("SELECT id, ts, kind, body FROM history ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
        return [{"id": i, "ts": t, "kind": k, "body": json.loads(b)} for i, t, k, b in rows]
