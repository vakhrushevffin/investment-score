import json
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from engine.qr006_review_queue import QUEUE, append, ingest, load, pending, warning_text

R = "UNRESOLVED_RECONCILIATION"
DAY = "2026-12-29"

class QueueTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.path = Path(self.dir.name)/"queue.jsonl"
        shutil.copyfile(QUEUE, self.path)

    def test_seed(self):
        rows = load(self.path)
        self.assertEqual([(r["ticker"],r["reason"]) for r in pending(rows)], [("HON", R)])
        self.assertIsNone(rows[0]["recorded_utc"])
        self.assertEqual(warning_text(self.path),"Требует проверки: HON")

    def detect(self, evidence="synthetic-check-1"):
        return ingest(self.path, [{"ticker":"FAKE","price_reconciliation":"NOT_TESTED",
                                  "corporate_actions_coverage":"UNKNOWN"}],
                      [{"ticker":"FAKE","unknown_event":True}], evidence, DAY)

    def test_ingest_repeat_append_and_reload(self):
        before = self.path.read_bytes()
        self.assertEqual(self.detect(),1)
        updated = self.path.read_bytes()
        self.assertTrue(updated.startswith(before))
        self.assertEqual(self.detect(),0)
        self.assertEqual(self.path.read_bytes(),updated)
        self.assertEqual(len(pending(load(self.path))),2)

    def test_observe_open_issue(self):
        self.detect()
        self.assertEqual(self.detect("synthetic-check-2"),1)
        self.assertEqual(load(self.path)[-1]["action"],"OBSERVE")
        self.assertEqual(len(pending(load(self.path))),2)

    def test_resolve_requires_new_evidence(self):
        before = self.path.read_bytes()
        with self.assertRaises(ValueError):
            append(self.path,[("HON",R,"RESOLVE","user-diagnostic-v4.3-2026-12-29",DAY)])
        self.assertEqual(self.path.read_bytes(),before)

    def test_resolve_reopen_history(self):
        before = self.path.read_bytes()
        self.assertEqual(append(self.path,[("HON",R,"RESOLVE","synthetic-review",DAY)]),1)
        self.assertEqual(append(self.path,[("HON",R,"RESOLVE","synthetic-review",DAY)]),0)
        self.assertFalse(pending(load(self.path)))
        self.assertIn("Полнота данных не подтверждена",warning_text(self.path))
        self.assertEqual(append(self.path,[("HON",R,"DETECT","synthetic-new",DAY)]),1)
        self.assertEqual(load(self.path)[-1]["action"],"REOPEN")
        self.assertTrue(self.path.read_bytes().startswith(before))

    def test_missing_observation_not_resolution(self):
        self.assertEqual(ingest(self.path,[],[],"synthetic-empty",DAY),0)
        self.assertEqual(len(pending(load(self.path))),1)

    def test_atomic_failure(self):
        before = self.path.read_bytes()
        with patch("engine.qr006_review_queue.os.replace",side_effect=OSError("disk")):
            with self.assertRaises(OSError): self.detect()
        self.assertEqual(self.path.read_bytes(),before)
        self.assertFalse(list(self.path.parent.glob(".qr006-*")))

    def test_invalid_batch_rolls_back(self):
        before = self.path.read_bytes()
        with self.assertRaises(ValueError):
            append(self.path,[("FAKE",R,"DETECT","synthetic-valid",DAY),("FAKE","INVALID","DETECT","synthetic-invalid",DAY)])
        self.assertEqual(self.path.read_bytes(),before)

    def test_tampered(self):
        self.path.write_text(self.path.read_text().replace("HON","FAKE"))
        with self.assertRaises(ValueError): load(self.path)
        with self.assertRaises(ValueError): self.detect()

    def test_missing(self):
        self.path.unlink()
        with self.assertRaises(OSError): load(self.path)

    def test_restore_bytes(self):
        saved = self.path.read_bytes()
        self.detect()
        self.path.write_bytes(saved)
        self.assertEqual(warning_text(self.path),"Требует проверки: HON")

    def test_invalid_evidence(self):
        before = self.path.read_bytes()
        with self.assertRaises(ValueError): self.detect("raw text not allowed")
        self.assertEqual(self.path.read_bytes(),before)

class InterfaceTests(unittest.TestCase):
    def test_page_warning(self):
        from streamlit.testing.v1 import AppTest
        app = AppTest.from_file(str(Path(__file__).resolve().parents[1]/"ui/qr006_data_quality.py")).run()
        self.assertFalse(app.exception)
        self.assertIn("Требует проверки: HON", [x.value for x in app.warning])
        self.assertEqual(len(app.dataframe),2)

    def test_page_failure(self):
        from streamlit.testing.v1 import AppTest
        with patch("engine.qr006_review_queue.load", side_effect=ValueError("bad ledger")):
            app = AppTest.from_file(str(Path(__file__).resolve().parents[1]/"ui/qr006_data_quality.py")).run()
        self.assertFalse(app.exception)
        self.assertIn("Требует проверки",app.error[0].value)
        self.assertFalse(app.dataframe)

if __name__ == "__main__": unittest.main()
