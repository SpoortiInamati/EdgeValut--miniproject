"""Stdlib unit tests for EdgeVault WAL framing, recovery inspection, and config."""

import importlib
import os
import tempfile
import unittest
from unittest.mock import patch

from backend.wal_persistence import SHUTDOWN_MARKER_PAYLOAD, Wal, kv_decode, kv_encode


class TestKvEncoding(unittest.TestCase):
    def test_round_trip_with_delimiters(self):
        payload = {
            "key": "PUMP-1|A",
            "note": "line1\nline2\r\n50%;x=y",
            "rid": "r-1",
        }
        encoded = kv_encode(payload)
        self.assertEqual(kv_decode(encoded), payload)

    def test_empty_decode(self):
        self.assertEqual(kv_decode(""), {})


class TestWalFramingAndInspection(unittest.TestCase):
    def test_append_sync_verify_and_special_chars(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            wal_path = os.path.join(tmpdir, "frames.wal")
            wal = Wal(wal_path)
            wal.open()
            try:
                tricky = "k|v\nline2\\slash\rend"
                lsn = wal.append(tricky)
                self.assertTrue(wal.sync())
                self.assertTrue(wal.verify(lsn))
            finally:
                wal.close()

            info = Wal.inspect(wal_path)
            self.assertEqual(info["bad_count"], 0)
            self.assertFalse(info["torn_tail"])
            self.assertFalse(info["midlog_corruption"])
            self.assertEqual(len(info["data_entries"]), 1)
            self.assertEqual(info["data_entries"][0]["payload"], tricky)

    def test_torn_tail_detected(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            wal_path = os.path.join(tmpdir, "torn.wal")
            wal = Wal(wal_path)
            wal.open()
            try:
                wal.append(kv_encode({"t": "K", "key": "P1"}))
                wal.sync()
            finally:
                wal.close()

            with open(wal_path, "a", encoding="utf-8") as f:
                f.write("99|deadbeef|partial")

            info = Wal.inspect(wal_path)
            self.assertEqual(info["bad_count"], 1)
            self.assertTrue(info["torn_tail"])
            self.assertFalse(info["midlog_corruption"])
            self.assertEqual(len(info["data_entries"]), 1)

    def test_midlog_corruption_detected(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            wal_path = os.path.join(tmpdir, "midlog.wal")
            wal = Wal(wal_path)
            wal.open()
            try:
                wal.append(kv_encode({"t": "K", "key": "P1"}))
                wal.sync()
            finally:
                wal.close()

            with open(wal_path, "a", encoding="utf-8") as f:
                f.write("99|deadbeef|corrupt\n")

            wal2 = Wal(wal_path)
            wal2.open()
            try:
                wal2.append(kv_encode({"t": "K", "key": "P2"}))
                wal2.sync()
            finally:
                wal2.close()

            info = Wal.inspect(wal_path)
            self.assertTrue(info["midlog_corruption"])
            self.assertFalse(info["torn_tail"])
            self.assertEqual(info["bad_count"], 1)

    def test_clean_shutdown_marker(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            wal_path = os.path.join(tmpdir, "clean.wal")
            wal = Wal(wal_path)
            wal.open()
            try:
                wal.append(kv_encode({"t": "K", "key": "P1"}))
                wal.append(SHUTDOWN_MARKER_PAYLOAD)
                wal.sync()
            finally:
                wal.close()

            info = Wal.inspect(wal_path)
            self.assertTrue(info["clean_shutdown"])
            self.assertEqual(len(info["data_entries"]), 1)


class TestConfigDefaults(unittest.TestCase):
    def test_no_hardcoded_secrets_or_supabase_keys(self):
        import backend.config as cfg

        clean_env = {
            k: v
            for k, v in os.environ.items()
            if k not in {
                "EDGEVAULT_SECRET_KEY",
                "EDGEVAULT_ALLOWED_ORIGINS",
                "SUPABASE_PROJECT_ID",
                "SUPABASE_URL",
                "SUPABASE_ANON_KEY",
                "SUPABASE_KEY",
                "SUPABASE_SERVICE_ROLE_KEY",
            }
        }
        with patch.dict(os.environ, clean_env, clear=True):
            reloaded = importlib.reload(cfg)
            self.assertEqual(reloaded.settings.SUPABASE_PROJECT_ID, "")
            self.assertEqual(reloaded.settings.SUPABASE_URL, "")
            self.assertEqual(reloaded.settings.SUPABASE_ANON_KEY, "")
            self.assertNotIn("edgevault-super-secure", reloaded.settings.SECRET_KEY)
            self.assertGreaterEqual(len(reloaded.settings.SECRET_KEY), 32)
            self.assertEqual(
                reloaded.settings.ALLOWED_ORIGINS,
                ["http://localhost:5000", "http://127.0.0.1:5000"],
            )


if __name__ == "__main__":
    unittest.main()
