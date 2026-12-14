import os
import unittest
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch

from fastapi import HTTPException
from fastapi.security import HTTPAuthorizationCredentials
from starlette.requests import Request

import auth_api


def login_request():
    return Request({
        "type": "http",
        "http_version": "1.1",
        "method": "POST",
        "scheme": "http",
        "path": "/auth/login",
        "raw_path": b"/auth/login",
        "query_string": b"",
        "headers": [],
        "client": ("192.0.2.50", 12345),
        "server": ("testserver", 80),
    })


class AuthSessionTests(unittest.TestCase):
    def setUp(self):
        auth_api._AUTH_SESSIONS.clear()
        auth_api._LOGIN_FAILURES.clear()

    def tearDown(self):
        auth_api._AUTH_SESSIONS.clear()
        auth_api._LOGIN_FAILURES.clear()

    def credentials(self, token):
        return HTTPAuthorizationCredentials(scheme="Bearer", credentials=token)

    def test_created_session_authenticates_user(self):
        user = {"id": 7, "login": "admin", "role": "admin"}
        token = auth_api.create_session(user)
        self.assertEqual(auth_api.get_current_user(self.credentials(token)), user)

    def test_new_session_prunes_expired_sessions(self):
        expired = auth_api.create_session({"id": 1, "role": "worker"})
        auth_api._AUTH_SESSIONS[expired]["expires"] = 0
        auth_api.create_session({"id": 2, "role": "admin"})
        self.assertNotIn(expired, auth_api._AUTH_SESSIONS)

    def test_concurrent_session_creation_produces_unique_tokens(self):
        with ThreadPoolExecutor(max_workers=8) as pool:
            tokens = list(pool.map(
                lambda index: auth_api.create_session({"id": index, "role": "worker"}),
                range(100),
            ))

        self.assertEqual(len(tokens), 100)
        self.assertEqual(len(set(tokens)), 100)
        self.assertTrue(all(token in auth_api._AUTH_SESSIONS for token in tokens))

    def test_session_expiration_uses_monotonic_clock(self):
        with patch("auth_api.time.monotonic", return_value=1000.0):
            token = auth_api.create_session({"id": 9, "role": "worker"})
        with patch("auth_api.time.monotonic", return_value=1000.0 + auth_api._SESSION_TTL_SECONDS):
            with self.assertRaises(HTTPException) as ctx:
                auth_api.get_current_user(self.credentials(token))

        self.assertEqual(ctx.exception.status_code, 401)
        self.assertNotIn(token, auth_api._AUTH_SESSIONS)

    def test_missing_credentials_are_rejected(self):
        with self.assertRaises(HTTPException) as ctx:
            auth_api.get_current_user(None)
        self.assertEqual(ctx.exception.status_code, 401)

    def test_unknown_token_is_rejected(self):
        with self.assertRaises(HTTPException) as ctx:
            auth_api.get_current_user(self.credentials("not-a-session"))
        self.assertEqual(ctx.exception.status_code, 401)

    def test_expired_session_is_rejected_and_removed(self):
        token = auth_api.create_session({"id": 7, "role": "admin"})
        auth_api._AUTH_SESSIONS[token]["expires"] = 0
        with self.assertRaises(HTTPException) as ctx:
            auth_api.get_current_user(self.credentials(token))
        self.assertEqual(ctx.exception.status_code, 401)
        self.assertNotIn(token, auth_api._AUTH_SESSIONS)

    def test_revoked_session_is_rejected(self):
        token = auth_api.create_session({"id": 7, "role": "admin"})
        auth_api.revoke_session(token)
        with self.assertRaises(HTTPException) as ctx:
            auth_api.get_current_user(self.credentials(token))
        self.assertEqual(ctx.exception.status_code, 401)

    def test_worker_cannot_use_admin_dependency(self):
        with self.assertRaises(HTTPException) as ctx:
            auth_api.require_admin({"id": 8, "role": "worker"})
        self.assertEqual(ctx.exception.status_code, 403)

    def test_revoke_user_sessions_keeps_current_token_and_revokes_other_sessions(self):
        current = auth_api.create_session({"id": 21, "role": "worker"})
        other = auth_api.create_session({"id": 21, "role": "worker"})
        unrelated = auth_api.create_session({"id": 22, "role": "worker"})

        revoked = auth_api.revoke_user_sessions(21, except_token=current)

        self.assertEqual(revoked, 1)
        self.assertIn(current, auth_api._AUTH_SESSIONS)
        self.assertNotIn(other, auth_api._AUTH_SESSIONS)
        self.assertIn(unrelated, auth_api._AUTH_SESSIONS)

    def test_login_rate_limit_blocks_repeated_failures_from_one_ip(self):
        request = login_request()
        keys = auth_api._login_rate_keys("worker-a", request)
        for _ in range(auth_api._LOGIN_IP_FAILURE_LIMIT):
            auth_api._record_login_failure(keys)

        with self.assertRaises(HTTPException) as ctx:
            auth_api._check_login_rate_limit("worker-a", request)

        self.assertEqual(ctx.exception.status_code, 429)
        self.assertIn("Retry-After", ctx.exception.headers)

    def test_login_rate_limit_blocks_repeated_failures_for_account_across_ips(self):
        keys = ("ip:192.0.2.1", "account:worker-a")
        for _ in range(auth_api._LOGIN_ACCOUNT_FAILURE_LIMIT):
            auth_api._record_login_failure(keys)

        with self.assertRaises(HTTPException) as ctx:
            auth_api._check_login_rate_limit(
                "worker-a",
                Request({
                    "type": "http", "http_version": "1.1", "method": "POST",
                    "scheme": "http", "path": "/auth/login", "raw_path": b"/auth/login",
                    "query_string": b"", "headers": [],
                    "client": ("192.0.2.2", 12345), "server": ("testserver", 80),
                }),
            )

        self.assertEqual(ctx.exception.status_code, 429)

    def test_admin_login_requires_explicit_environment_password(self):
        with patch.dict(os.environ, {}, clear=True):
            with self.assertRaises(HTTPException) as ctx:
                auth_api.login(auth_api.LoginRequest(login="admin", password="legacy-default-password"), request=login_request())
        self.assertEqual(ctx.exception.status_code, 503)

    def test_admin_login_creates_server_side_session(self):
        with patch.dict(os.environ, {"NEVZ_ADMIN_PASSWORD": "test-only-password"}, clear=True):
            result = auth_api.login(
                auth_api.LoginRequest(login="admin", password="test-only-password"), request=login_request()
            )
        self.assertTrue(result["success"])
        self.assertEqual(
            auth_api.get_current_user(self.credentials(result["token"]))["role"],
            "admin",
        )


if __name__ == "__main__":
    unittest.main()
