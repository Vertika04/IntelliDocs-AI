import unittest

import requests

from tests.helpers import PASSWORD, Server


class AuthTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.srv = Server().start()

    @classmethod
    def tearDownClass(cls):
        cls.srv.stop()

    def test_signup_validation(self):
        s = self.srv
        r = requests.post(s.url + "/auth/signup", json={"name": "A", "email": "bad", "password": "weak", "confirm_password": "other"})
        self.assertEqual(r.status_code, 422)
        for fragment in ("full name", "valid email", "at least 8", "do not match"):
            self.assertIn(fragment, r.json()["detail"])

    def test_duplicate_email_case_insensitive(self):
        self.assertEqual(self.srv.signup("dup@example.com").status_code, 201)
        r = self.srv.signup("DUP@example.com")
        self.assertEqual(r.status_code, 409)
        self.assertIn("already exists", r.json()["detail"])

    def test_password_not_stored_in_plain_text(self):
        import sqlite3
        from backend.config import get_settings
        self.srv.signup("hash@example.com")
        row = sqlite3.connect(get_settings().db_path).execute("SELECT password_hash FROM users WHERE email='hash@example.com'").fetchone()
        self.assertNotIn(PASSWORD, row[0])
        self.assertGreater(len(row[0]), 40)

    def test_login_wrong_credentials(self):
        self.srv.signup("login@example.com")
        wrong = self.srv.login("login@example.com", "Wrong1234")
        unknown = self.srv.login("nobody@example.com")
        self.assertEqual(wrong.status_code, 401)
        self.assertEqual(unknown.status_code, 401)
        self.assertEqual(wrong.json()["detail"], unknown.json()["detail"])  # no account enumeration

    def test_login_me_logout_flow(self):
        c = self.srv.user("flow@example.com")
        me = c.get("/auth/me")
        self.assertEqual(me.status_code, 200)
        self.assertEqual(me.json()["email"], "flow@example.com")
        self.assertEqual(c.post("/auth/logout").status_code, 200)
        self.assertEqual(c.get("/auth/me").status_code, 401)  # token is dead after logout

    def test_protected_endpoints_need_login(self):
        for path in ("/documents", "/stats", "/history", "/quizzes", "/flashcards/sets", "/summaries", "/translations"):
            self.assertEqual(requests.get(self.srv.url + path).status_code, 401, path)
        bad = requests.get(self.srv.url + "/documents", headers={"Authorization": "Bearer not-a-real-token"})
        self.assertEqual(bad.status_code, 401)

    def test_lockout_after_repeated_failures(self):
        self.srv.signup("lock@example.com")
        codes = [self.srv.login("lock@example.com", "Bad12345x").status_code for _ in range(6)]
        self.assertEqual(codes[:5], [401] * 5)
        self.assertEqual(codes[5], 429)
        self.assertEqual(self.srv.login("lock@example.com").status_code, 429)  # even the right password is refused
        from backend import security
        security.throttle.reset("lock@example.com")


if __name__ == "__main__":
    unittest.main()
