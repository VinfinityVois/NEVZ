import unittest

from password_security import (
    ITERATIONS,
    hash_password,
    is_password_hash,
    needs_rehash,
    verify_password,
)


class PasswordSecurityTests(unittest.TestCase):
    def test_hash_is_not_plaintext_and_uses_configured_work_factor(self):
        password = "N3vz-Strong-Test-Pass!"
        encoded = hash_password(password)

        self.assertNotEqual(encoded, password)
        self.assertTrue(is_password_hash(encoded))
        self.assertEqual(int(encoded.split("$")[1]), ITERATIONS)

    def test_same_password_gets_unique_salts(self):
        first = hash_password("Same-password-123")
        second = hash_password("Same-password-123")

        self.assertNotEqual(first, second)
        self.assertTrue(verify_password("Same-password-123", first))
        self.assertTrue(verify_password("Same-password-123", second))

    def test_wrong_password_is_rejected(self):
        encoded = hash_password("Correct-password-123")

        self.assertFalse(verify_password("Wrong-password-123", encoded))

    def test_malformed_hash_is_rejected_without_exception(self):
        for encoded in (
            "pbkdf2_sha256$bad$salt$digest",
            "pbkdf2_sha256$600000$xyz$xyz",
            "pbkdf2_sha256$600000$" + ("00" * 16) + "$00",
        ):
            with self.subTest(encoded=encoded):
                self.assertFalse(verify_password("any-password", encoded))
                self.assertTrue(needs_rehash(encoded))

    def test_empty_or_overlong_password_is_rejected(self):
        with self.assertRaises(ValueError):
            hash_password("")
        with self.assertRaises(ValueError):
            hash_password("x" * 1025)
        self.assertFalse(verify_password("x" * 1025, hash_password("valid-password")))

    def test_legacy_plaintext_is_marked_for_rehash(self):
        self.assertFalse(is_password_hash("legacy-plaintext"))
        self.assertTrue(needs_rehash("legacy-plaintext"))
        self.assertFalse(verify_password("legacy-plaintext", "legacy-plaintext"))


if __name__ == "__main__":
    unittest.main()
