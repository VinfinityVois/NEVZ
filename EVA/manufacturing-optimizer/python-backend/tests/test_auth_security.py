import os
import unittest
from unittest.mock import patch

from fastapi import HTTPException
from fastapi.security import HTTPAuthorizationCredentials

import auth_api


class AuthSessionTests(unittest.TestCase):
    def setUp(self):
        auth_api._AUTH_SESSIONS.clear()

    def tearDown(self):
        auth_api._AUTH_SESSIONS.clear()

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

    def test_admin_login_requires_explicit_environment_password(self):
        with patch.dict(os.environ, {}, clear=True):
            with self.assertRaises(HTTPException) as ctx:
                auth_api.login(auth_api.LoginRequest(login="admin", password="legacy-default-password"))
        self.assertEqual(ctx.exception.status_code, 503)

    def test_admin_login_creates_server_side_session(self):
        with patch.dict(os.environ, {"NEVZ_ADMIN_PASSWORD": "test-only-password"}, clear=True):
            result = auth_api.login(
                auth_api.LoginRequest(login="admin", password="test-only-password")
            )
        self.assertTrue(result["success"])
        self.assertEqual(
            auth_api.get_current_user(self.credentials(result["token"]))["role"],
            "admin",
        )


if __name__ == "__main__":
    unittest.main()
