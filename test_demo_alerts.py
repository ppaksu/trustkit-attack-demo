import sqlite3
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from demo_alerts import try_llm_followup, wait_for_initial_alert


class DemoAlertTests(unittest.TestCase):
    def test_initial_alert_waits_for_retry_and_exact_case_receipt(self):
        with tempfile.TemporaryDirectory() as folder:
            db = Path(folder) / "cases.sqlite"
            with sqlite3.connect(db) as connection:
                connection.execute("""CREATE TABLE discord_alert_delivery (
                    genesis_hash TEXT, case_id TEXT, signature TEXT,
                    delivered_unix_ns INTEGER, next_attempt_unix_ns INTEGER,
                    last_error TEXT)""")
                connection.execute("""INSERT INTO discord_alert_delivery VALUES
                    ('g', 'different-case', 's', 1, 0, NULL)""")
            attempts = 0

            def deliver_once():
                nonlocal attempts
                attempts += 1
                with sqlite3.connect(db) as connection:
                    if attempts == 1:
                        connection.execute("""INSERT INTO discord_alert_delivery VALUES
                            ('g', 'case', 's', NULL, 0, 'http_status_503')""")
                    else:
                        connection.execute("""UPDATE discord_alert_delivery
                            SET delivered_unix_ns=2, last_error=NULL
                            WHERE genesis_hash='g' AND case_id='case' AND signature='s'""")

            with mock.patch("demo_alerts.time.sleep"):
                wait_for_initial_alert(db, "g", "case", "s", deliver_once)
            self.assertEqual(attempts, 2)

    def test_initial_alert_fails_closed_after_deadline(self):
        with tempfile.TemporaryDirectory() as folder:
            db = Path(folder) / "cases.sqlite"
            with sqlite3.connect(db) as connection:
                connection.execute("""CREATE TABLE discord_alert_delivery (
                    genesis_hash TEXT, case_id TEXT, signature TEXT,
                    delivered_unix_ns INTEGER, next_attempt_unix_ns INTEGER,
                    last_error TEXT)""")
            with self.assertRaisesRegex(RuntimeError, "not confirmed"):
                wait_for_initial_alert(db, "g", "case", "s", lambda: None, timeout=0.01)

    def test_llm_waits_for_finality_and_retries_bad_free_model_output(self):
        dry = iter([{"route": "defer"}, {"route": "review"}])
        live = iter([{"llm_status": "rejected_model_output"},
                     {"llm_status": "schema_validated", "discord_delivered": True}])
        with mock.patch("demo_alerts.time.sleep"):
            result = try_llm_followup(lambda: next(dry), lambda: next(live))
        self.assertEqual(result["status"], "delivered")

    def test_llm_failure_never_changes_defense_result(self):
        result = try_llm_followup(lambda: {"route": "review"},
                                  lambda: (_ for _ in ()).throw(RuntimeError("API unavailable")))
        self.assertEqual(result["status"], "unavailable")

    def test_llm_timeout_is_optional(self):
        result = try_llm_followup(
            lambda: {"route": "review"},
            lambda: (_ for _ in ()).throw(subprocess.TimeoutExpired("llm", 10)),
        )
        self.assertEqual(result["status"], "unavailable")


if __name__ == "__main__":
    unittest.main()
