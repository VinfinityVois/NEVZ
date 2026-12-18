"""Password hashing, legacy migration and login throttling tests."""
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi import HTTPException, Request

import auth_api
from password_security import hash_password, is_password_hash, needs_rehash, verify_password


def make_request(host="192.0.2.10"):
    return Request({
        "type": "http",
        "http_version": "1.1",
        "method": "POST",
        "scheme": "http",
        "path": "/auth/login",
        "raw_path": b"/auth/login",
        "query_string": b"",
        "headers": [],
        "client": (host, 12345),
        "server": ("testserver", 80),
    })


class PasswordHashTests(unittest.TestCase):
    def test_hash_is_salted_and_verifiable(self):
        first = hash_password("correct horse battery")
        second = hash_password("correct horse battery")
        self.assertNotEqual(first, second)
        self.assertTrue(is_password_hash(first))
        self.assertTrue(verify_password("correct horse battery", first))
        self.assertFalse(verify_password("wrong password", first))

    def test_hash_format_requires_valid_work_factor_and_digest(self):
        self.assertFalse(verify_password("password", "pbkdf2_sha256$999999999$aa$bb"))
        self.assertFalse(verify_password("password", "pbkdf2_sha256$600000$bad$bad"))
        self.assertTrue(needs_rehash(None))
        self.assertFalse(needs_rehash(hash_password("another password")))

    def test_empty_and_oversized_passwords_are_rejected(self):
        with self.assertRaises(ValueError):
            hash_password("")
        with self.assertRaises(ValueError):
            hash_password("x" * 1025)
        self.assertFalse(verify_password("x" * 1025, hash_password("valid password")))


class PasswordAuthenticationTests(unittest.TestCase):
    def setUp(self):
        auth_api._AUTH_SESSIONS.clear()
        auth_api._LOGIN_FAILURES.clear()
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp_dir.name) / "auth-test.sqlite"
        conn = sqlite3.connect(self.db_path)
        conn.execute("""
            CREATE TABLE workers (
                id INTEGER PRIMARY KEY,
                name TEXT,
                role TEXT,
                brigade_id INTEGER,
                login TEXT UNIQUE,
                password TEXT,
                is_brigadier INTEGER DEFAULT 0
            )
        """)
        conn.execute(
            "INSERT INTO workers (id, name, role, brigade_id, login, password, is_brigadier) "
            "VALUES (7, 'Test Worker', 'worker', 2, 'test-worker', 'legacy-secret', 0)"
        )
        conn.commit()
        conn.close()
        self.db_patch = patch("auth_api.get_conn", side_effect=self.connect)
        self.db_patch.start()

    def tearDown(self):
        self.db_patch.stop()
        auth_api._AUTH_SESSIONS.clear()
        auth_api._LOGIN_FAILURES.clear()
        self.temp_dir.cleanup()

    def connect(self):
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def test_successful_legacy_login_upgrades_password_hash(self):
        result = auth_api.login(
            auth_api.LoginRequest(login="test-worker", password="legacy-secret"),
            request=make_request(),
        )
        self.assertTrue(result["success"])
        self.assertEqual(result["user"]["id"], 7)
        conn = self.connect()
        stored = conn.execute("SELECT password FROM workers WHERE id = 7").fetchone()[0]
        conn.close()
        self.assertTrue(is_password_hash(stored))
        self.assertTrue(verify_password("legacy-secret", stored))

    def test_legacy_unicode_password_is_migrated(self):
        conn = self.connect()
        conn.execute(
            "INSERT INTO workers (id, name, role, brigade_id, login, password, is_brigadier) "
            "VALUES (8, 'Unicode Worker', 'worker', 2, 'unicode-worker', 'пароль-с-кириллицей', 0)"
        )
        conn.commit()
        conn.close()
        result = auth_api.login(
            auth_api.LoginRequest(login="unicode-worker", password="пароль-с-кириллицей"),
            request=make_request("192.0.2.12"),
        )
        self.assertTrue(result["success"])
        conn = self.connect()
        stored = conn.execute("SELECT password FROM workers WHERE id = 8").fetchone()[0]
        conn.close()
        self.assertTrue(verify_password("пароль-с-кириллицей", stored))

    def test_hashed_password_authenticates_without_rehash(self):
        encoded = hash_password("new-secret-password")
        conn = self.connect()
        conn.execute("UPDATE workers SET password = ? WHERE id = 7", (encoded,))
        conn.commit()
        conn.close()
        result = auth_api.login(
            auth_api.LoginRequest(login="test-worker", password="new-secret-password"),
            request=make_request("192.0.2.11"),
        )
        self.assertTrue(result["success"])
        conn = self.connect()
        stored = conn.execute("SELECT password FROM workers WHERE id = 7").fetchone()[0]
        conn.close()
        self.assertEqual(stored, encoded)

    def test_login_throttles_repeated_failures_by_ip(self):
        request = make_request("192.0.2.22")
        for _ in range(auth_api._LOGIN_IP_FAILURE_LIMIT):
            with self.assertRaises(HTTPException) as ctx:
                auth_api.login(
                    auth_api.LoginRequest(login="missing-user", password="wrong"),
                    request=request,
                )
            self.assertEqual(ctx.exception.status_code, 401)
        with self.assertRaises(HTTPException) as ctx:
            auth_api.login(
                auth_api.LoginRequest(login="another-missing-user", password="wrong"),
                request=request,
            )
        self.assertEqual(ctx.exception.status_code, 429)
        self.assertIn("Retry-After", ctx.exception.headers)

    def test_cooldown_starts_a_fresh_failure_window(self):
        now = [1000.0]
        request = make_request("192.0.2.24")
        with patch("auth_api.time.monotonic", side_effect=lambda: now[0]):
            for _ in range(auth_api._LOGIN_IP_FAILURE_LIMIT):
                with self.assertRaises(HTTPException):
                    auth_api.login(
                        auth_api.LoginRequest(login="missing-user", password="wrong"),
                        request=request,
                    )
            now[0] += auth_api._LOGIN_BLOCK_SECONDS + 1
            for _ in range(2):
                with self.assertRaises(HTTPException) as ctx:
                    auth_api.login(
                        auth_api.LoginRequest(login="missing-user", password="wrong"),
                        request=request,
                    )
                self.assertEqual(ctx.exception.status_code, 401)

    def test_admin_hash_environment_variable_is_supported(self):
        encoded = hash_password("admin-secret-password")
        with patch.dict(os.environ, {"NEVZ_ADMIN_PASSWORD_HASH": encoded}, clear=True):
            result = auth_api.login(
                auth_api.LoginRequest(login="admin", password="admin-secret-password"),
                request=make_request("192.0.2.33"),
            )
        self.assertEqual(result["user"]["role"], "admin")

    def test_password_change_verifies_current_password_and_stores_hash(self):
        auth_api.change_password(
            auth_api.PasswordChange(
                worker_id=7,
                old_password="legacy-secret",
                new_password="brand-new-secret",
            ),
            user={"id": 7, "role": "worker"},
        )
        conn = self.connect()
        stored = conn.execute("SELECT password FROM workers WHERE id = 7").fetchone()[0]
        conn.close()
        self.assertTrue(is_password_hash(stored))
        self.assertTrue(verify_password("brand-new-secret", stored))

    def test_password_change_rejects_wrong_current_password(self):
        with self.assertRaises(HTTPException) as ctx:
            auth_api.change_password(
                auth_api.PasswordChange(
                    worker_id=7,
                    old_password="incorrect",
                    new_password="brand-new-secret",
                ),
                user={"id": 7, "role": "worker"},
            )
        self.assertEqual(ctx.exception.status_code, 400)


    def test_auth_database_path_honors_nevz_db_path(self):
        configured = str(self.db_path.resolve())
        with patch.dict(os.environ, {"NEVZ_DB_PATH": configured}):
            self.assertEqual(configured, str(Path(auth_api.get_db_path()).resolve()))


if __name__ == "__main__":
    unittest.main()
