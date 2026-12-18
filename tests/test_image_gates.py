import importlib.util
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, ROOT / path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


gate = load("quality_gate", "actions/quality-gate/wait.py")


class QualityGateTests(unittest.TestCase):
    def test_requires_all_jobs_and_uses_latest_attempt(self):
        jobs = [
            {"name": "test", "id": 1, "status": "completed", "conclusion": "failure"},
            {"name": "test", "id": 2, "status": "completed", "conclusion": "success"},
        ]
        self.assertEqual(gate.result(jobs, ["test", "lint"]), ["lint"])
        self.assertEqual(gate.result(jobs, ["test"]), [])

    def test_failure_skipped_and_cancelled_never_pass(self):
        for conclusion in ("failure", "cancelled", "skipped", "timed_out"):
            with self.subTest(conclusion=conclusion), self.assertRaises(ValueError):
                gate.result(
                    [
                        {
                            "id": 1,
                            "name": "test",
                            "status": "completed",
                            "conclusion": conclusion,
                        }
                    ],
                    ["test"],
                )

    def test_running_job_waits(self):
        self.assertEqual(
            gate.result([{"id": 1, "name": "test", "status": "in_progress"}], ["test"]),
            ["test"],
        )
