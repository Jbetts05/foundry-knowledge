from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from app.api import main as api
from lab import runlog


class RunLogsTests(unittest.TestCase):
    def test_all_committed_run_logs_finished_ok(self):
        runs = api.manifest()["runs"]
        self.assertTrue(runs, "Expected committed run logs under runs/")
        bad = {name: info for name, info in runs.items() if info["status"] != "ok"}
        self.assertEqual(bad, {}, f"Found failed or incomplete committed run logs: {bad}")

    def test_log_info_uses_latest_started_timestamp_on_appended_logs(self):
        with TemporaryDirectory() as tmp:
            p = Path(tmp) / "sample.log"
            p.write_text(
                "# sample: First title\n"
                "# started 2026-12-08T10:00:00+00:00\n"
                "# FAILED after 1.0s: boom\n\n"
                "# sample: Second title\n"
                "# started 2026-12-18T15:00:00+00:00\n"
                "# finished OK in 2.0s\n",
                encoding="utf-8",
            )
            with patch.object(api, "RUNS", Path(tmp)):
                info = api.log_info("sample")
        self.assertEqual(info["status"], "ok")
        self.assertEqual(info["started"], "2026-12-18T15:00:00+00:00")
        self.assertEqual(info["title"], "First title")

    def test_atomic_run_preserves_previous_completed_log_until_exit(self):
        with TemporaryDirectory() as tmp:
            runs_dir = Path(tmp)
            target = runs_dir / "deploy.log"
            target.write_text("# deploy: Old\n# started 2026-12-01T00:00:00+00:00\n# finished OK in 1.0s\n",
                              encoding="utf-8")
            with patch.object(runlog, "RUNS", runs_dir):
                with runlog.run("deploy", "New", atomic=True):
                    # While still running, target still holds the previous completed log.
                    self.assertIn("# finished OK in 1.0s", target.read_text(encoding="utf-8"))
            final = target.read_text(encoding="utf-8")
            self.assertIn("# deploy: New", final)
            self.assertIn("# finished OK", final)
            self.assertFalse((runs_dir / "_deploy.log.tmp").exists())


if __name__ == "__main__":
    unittest.main()
