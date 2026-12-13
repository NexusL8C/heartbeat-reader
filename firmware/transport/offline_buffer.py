"""SQLite ring buffer so vitals and alerts are preserved during network/BLE outages."""

from __future__ import annotations

import json
import sqlite3
import threading
import time
from typing import Any, Dict, List, Tuple


class OfflineBuffer:
    """Thread-safe persistent FIFO queue backed by SQLite."""

    def __init__(self, db_path: str = "offline_queue.db", max_records: int = 5000) -> None:
        self.db_path = db_path
        self.max_records = max_records
        self._lock = threading.Lock()
        self._conn = sqlite3.connect(db_path, check_same_thread=False)
        self._conn.execute(
            """
            CREATE TABLE IF NOT EXISTS outbound_queue (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                topic TEXT NOT NULL,
                payload TEXT NOT NULL,
                created_at REAL NOT NULL
            )
            """
        )
        self._conn.commit()

    def enqueue(self, topic: str, payload: Dict[str, Any]) -> None:
        with self._lock:
            self._conn.execute(
                "INSERT INTO outbound_queue (topic, payload, created_at) VALUES (?, ?, ?)",
                (topic, json.dumps(payload), time.time()),
            )
            # Prune oldest entries if exceeding ring limit
            self._conn.execute(
                """
                DELETE FROM outbound_queue
                WHERE id NOT IN (
                    SELECT id FROM outbound_queue ORDER BY id DESC LIMIT ?
                )
                """,
                (self.max_records,),
            )
            self._conn.commit()

    def peek_batch(self, limit: int = 50) -> List[Tuple[int, str, Dict[str, Any]]]:
        with self._lock:
            cur = self._conn.execute(
                "SELECT id, topic, payload FROM outbound_queue ORDER BY id ASC LIMIT ?",
                (limit,),
            )
            rows = cur.fetchall()
        return [(row[0], row[1], json.loads(row[2])) for row in rows]

    def delete_ids(self, ids: List[int]) -> None:
        if not ids:
            return
        with self._lock:
            placeholders = ",".join("?" for _ in ids)
            self._conn.execute(f"DELETE FROM outbound_queue WHERE id IN ({placeholders})", ids)
            self._conn.commit()

    def count(self) -> int:
        with self._lock:
            cur = self._conn.execute("SELECT COUNT(*) FROM outbound_queue")
            return int(cur.fetchone()[0])

    def close(self) -> None:
        with self._lock:
            self._conn.close()
