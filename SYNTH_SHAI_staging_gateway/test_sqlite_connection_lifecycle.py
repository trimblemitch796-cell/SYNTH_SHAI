"""Offline SQLite lifecycle regression tests (144 HOLD).

Use real disposable databases and track explicit close() calls even on
Python versions without SQLite ResourceWarning support. No service calls.
"""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import os
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from SYNTH_SHAI_staging_gateway import pilot_security as security


class TrackedConnection(sqlite3.Connection):
    closed = False

    def close(self):
        super().close()
        self.closed = True


class GatewayConnectionTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = str(Path(directory.name) / "gate.sqlite")
        self.real_connect = sqlite3.connect
        self.connections = []

        def connect(*args, **kwargs):
            conn = self.real_connect(*args, **kwargs, factory=TrackedConnection)
            self.connections.append(conn)
            return conn

        env = patch.dict(os.environ, {
            "SHAI_GATEWAY_DB": self.path,
            "SHAI_SESSION_ISSUER": "https://identity.example.invalid",
            "SHAI_SESSION_AUDIENCE": "shai-staging",
            "SHAI_SESSION_PUBLIC_KEY_HEX": "00" * 32,
        })
        env.start()
        self.addCleanup(env.stop)
        tracker = patch.object(security.sqlite3, "connect", connect)
        tracker.start()
        self.addCleanup(tracker.stop)
        self.addCleanup(self.assert_all_closed)
        security.initialize_store(self.path)
        self.identity = security.Session("test-user", "test-session")

    def assert_all_closed(self):
        # Retain references so GC cannot disguise a missing close().
        leaked = [conn for conn in self.connections if not conn.closed]
        try:
            self.assertTrue(self.connections, "connection tracker was never exercised")
            self.assertEqual(len(leaked), 0, "SQLite connections not explicitly closed")
        finally:
            for conn in leaked:
                conn.close()

    def count(self):
        with closing(self.real_connect(self.path)) as db:
            return db.execute("SELECT COUNT(*) FROM accepted").fetchone()[0]

    def test_initialize_and_reserve_close(self):
        self.assertTrue(self.connections[0].closed)
        self.assertEqual(security.reserve_request(self.identity, now=1200), "accepted")
        self.assertEqual(self.count(), 1)
        self.assert_all_closed()

    def test_revocation_persists_and_closes(self):
        security.revoke_session(self.path, self.identity.jti)
        self.assertEqual(security.reserve_request(self.identity, now=1200), "revoked")
        self.assertEqual(self.count(), 0)
        self.assert_all_closed()

    def test_quota_denial_closes(self):
        for _ in range(security.MAX_USER_MINUTE):
            self.assertEqual(security.reserve_request(self.identity, now=1200), "accepted")
        self.assertEqual(security.reserve_request(self.identity, now=1200), "limited")
        self.assertEqual(self.count(), security.MAX_USER_MINUTE)
        self.assert_all_closed()

    def test_failed_insert_rolls_back_and_closes(self):
        with closing(self.real_connect(self.path)) as db, db:
            db.execute("CREATE TRIGGER reject_insert BEFORE INSERT ON accepted "
                       "BEGIN SELECT RAISE(ABORT, 'test failure'); END")
        self.assertEqual(security.reserve_request(self.identity, now=1200), "unavailable")
        self.assertEqual(self.count(), 0)
        self.assert_all_closed()
        with closing(self.real_connect(self.path)) as db, db:
            db.execute("DROP TRIGGER reject_insert")
        self.assertEqual(security.reserve_request(self.identity, now=1200), "accepted")
        self.assertEqual(self.count(), 1)

    def test_invalid_schema_fails_closed(self):
        with closing(self.real_connect(self.path)) as db, db:
            db.execute("DROP TABLE revoked")
        self.assertEqual(security.reserve_request(self.identity, now=1200), "unavailable")
        self.assertEqual(self.count(), 0)
        self.assert_all_closed()

    def test_missing_database_does_not_recreate(self):
        os.unlink(self.path)
        count = len(self.connections)
        self.assertEqual(security.reserve_request(self.identity, now=1200), "unavailable")
        self.assertFalse(Path(self.path).exists())
        self.assertEqual(len(self.connections), count)

    def test_concurrent_quota_and_closure(self):
        with ThreadPoolExecutor(max_workers=6) as pool:
            outcomes = list(pool.map(
                lambda _: security.reserve_request(self.identity, now=1200),
                range(6),
            ))
        self.assertEqual(outcomes.count("accepted"), security.MAX_USER_MINUTE)
        self.assertEqual(outcomes.count("limited"), 6 - security.MAX_USER_MINUTE)
        self.assertEqual(self.count(), security.MAX_USER_MINUTE)
        self.assert_all_closed()


if __name__ == "__main__":
    unittest.main()
