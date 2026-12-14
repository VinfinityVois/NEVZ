"""Security regression tests for the in-memory bearer session registry."""

import unittest
from unittest.mock import patch

from fastapi import HTTPException
from fastapi.security import HTTPAuthorizationCredentials

import auth_api


class AuthSessionSecurityTests(unittest.TestCase):
    def setUp(self):
        auth_api._AUTH_SESSIONS.clear()

    def tearDown(self):
        auth_api._AUTH_SESSIONS.clear()

    def credentials(self, token):
        return HTTPAuthorizationCredentials(scheme="Bearer", credentials=token)

    def test_missing_credentials_are_rejected(self):
        with self.assertRaises(HTTPException) as ctx:
            auth_api.get_current_user(None)
        self.assertEqual(ctx.exception.status_code, 401)

    def test_unknown_token_is_rejected(self):
        with self.assertRaises(HTTPException) as ctx:
            auth_api.get_current_user(self.credentials("unknown-token"))
        self.assertEqual(ctx.exception.status_code, 401)

    def test_valid_admin_session_is_accepted(self):
        user = {"id": 0, "login": "admin", "role": "admin"}
        token = auth_api.create_session(user)
        current = auth_api.get_current_user(self.credentials(token))
        self.assertEqual(current, user)
        self.assertEqual(auth_api.require_admin(current), user)

    def test_worker_session_cannot_access_admin_dependency(self):
        token = auth_api.create_session({"id": 17, "role": "worker"})
        current = auth_api.get_current_user(self.credentials(token))
        with self.assertRaises(HTTPException) as ctx:
            auth_api.require_admin(current)
        self.assertEqual(ctx.exception.status_code, 403)

    def test_expired_session_is_rejected_and_removed(self):
        token = auth_api.create_session({"id": 0, "role": "admin"})
        with patch.object(auth_api.time, "time", return_value=auth_api._AUTH_SESSIONS[token]["expires"] + 1):
            with self.assertRaises(HTTPException) as ctx:
                auth_api.get_current_user(self.credentials(token))
        self.assertEqual(ctx.exception.status_code, 401)
        self.assertNotIn(token, auth_api._AUTH_SESSIONS)

    def test_revoked_session_is_rejected(self):
        token = auth_api.create_session({"id": 0, "role": "admin"})
        auth_api.revoke_session(token)
        with self.assertRaises(HTTPException) as ctx:
            auth_api.get_current_user(self.credentials(token))
        self.assertEqual(ctx.exception.status_code, 401)


if __name__ == "__main__":
    unittest.main()
