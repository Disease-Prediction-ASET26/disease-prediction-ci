import re
import unittest
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]


def workflow(name):
    return yaml.safe_load((ROOT / ".github/workflows" / name).read_text())


class WorkflowTests(unittest.TestCase):
    def test_pull_request_jobs_reject_forks(self):
        for path in (ROOT / ".github/workflows").glob("*.yml"):
            for name, job in yaml.safe_load(path.read_text())["jobs"].items():
                if path.name == "owasp-refresh.yml":
                    continue
                condition = job.get("if", "")
                with self.subTest(workflow=path.name, job=name):
                    self.assertIn("github.event_name != 'pull_request'", condition)
                    self.assertIn(
                        "github.event.pull_request.head.repo.full_name == github.repository",
                        condition,
                    )

    def test_secret_scan_reports_finding_metadata_without_secret_values(self):
        steps = workflow("secret-scan.yml")["jobs"]["secret-scan"]["steps"]
        scan = next(
            step
            for step in steps
            if step.get("name") == "Scan changed commits for secrets"
        )
        run = scan["run"]

        self.assertIn("--redact=100", run)
        self.assertIn("--report-format json", run)
        self.assertIn("--report-path", run)
        for field in (
            "RuleID",
            "File",
            "StartLine",
            "EndLine",
            "Commit",
            "Fingerprint",
        ):
            with self.subTest(field=field):
                self.assertIn(field, run)
        for field in ("Secret", "Match", "Line"):
            with self.subTest(field=field):
                self.assertNotIn(f".{field}", run)

    def test_publish_requires_fixable_vulnerability_scan_to_pass(self):
        steps = workflow("container.yml")["jobs"]["containerize"]["steps"]
        build = next(step for step in steps if step.get("name") == "containerize")
        scan = next(step for step in steps if step.get("name") == "scan")
        gate = next(
            step
            for step in steps
            if step.get("name") == "Block images with fixable HIGH or CRITICAL findings"
        )
        publish = next(
            step for step in steps if step.get("with", {}).get("command") == "stage"
        )
        self.assertTrue(build["with"]["load"])
        self.assertFalse(build["with"]["push"])
        self.assertEqual(scan["with"]["exit-code"], "0")
        self.assertEqual(scan["with"]["severity"], "HIGH,CRITICAL")
        self.assertFalse(scan["with"]["ignore-unfixed"])
        self.assertEqual(gate["with"]["exit-code"], "1")
        self.assertEqual(gate["with"]["severity"], "HIGH,CRITICAL")
        self.assertTrue(gate["with"]["ignore-unfixed"])
        self.assertLess(steps.index(scan), steps.index(gate))
        self.assertLess(steps.index(gate), steps.index(publish))
        job = workflow("container.yml")["jobs"]["containerize"]
        platforms = {item["arch"] for item in job["strategy"]["matrix"]["include"]}
        self.assertEqual(platforms, {"amd64", "arm64"})
        index = workflow("container.yml")["jobs"]["publish"]
        self.assertEqual(index["needs"], ["resolve", "containerize"])
        self.assertIn("should-publish", index["if"])
        self.assertTrue(
            any(
                step.get("with", {}).get("command") == "index"
                for step in index["steps"]
            )
        )

    def test_container_workflow_publishes_semver_and_digest_references(self):
        document = workflow("container.yml")
        on = document.get("on", document.get(True))
        call = on["workflow_call"]
        self.assertTrue(call["inputs"]["version-file"]["required"])
        self.assertIn("image-reference", call["outputs"])
        self.assertIn("image-digest", call["outputs"])
        self.assertIn("release-tag", call["outputs"])
        self.assertIn("baseline-tag", call["outputs"])
        self.assertIn("should-publish", call["outputs"])
        resolver = document["jobs"]["resolve"]
        self.assertEqual(resolver["steps"][0]["with"]["fetch-depth"], 0)
        self.assertIn("registry/version.py", resolver["steps"][-1]["run"])
        steps = document["jobs"]["containerize"]["steps"]
        build = next(step for step in steps if step.get("name") == "containerize")
        self.assertIn("org.opencontainers.image.version", build["with"]["labels"])
        self.assertNotIn("ci.run=", build["with"]["labels"])
        stage = next(
            step for step in steps if step.get("with", {}).get("command") == "stage"
        )
        self.assertIn("needs.resolve.outputs.version", stage["env"]["IMAGE_VERSION"])
        publisher = document["jobs"]["publish"]
        self.assertIn("image-reference", publisher["outputs"])
        self.assertIn("image-digest", publisher["outputs"])
        updater = document["jobs"]["update-gitops"]
        self.assertIn("outputs.image-reference", updater["if"])
        self.assertTrue(
            any(
                step.get("with", {}).get("image")
                == "${{ needs.publish.outputs.image-reference }}"
                for step in updater["steps"]
            )
        )
        tag_workflow = workflow("release-tag.yml")
        self.assertEqual(tag_workflow["permissions"]["contents"], "write")
        self.assertIn("GITHUB_TOKEN", tag_workflow["jobs"]["tag"]["steps"][-1]["env"])

    def test_change_scope_fails_open_on_main_and_limits_develop_checks(self):
        action = (ROOT / "actions/change-scope/action.yml").read_text()
        detector = (ROOT / "actions/change-scope/detect.py").read_text()
        self.assertIn("steps.detect.outputs.containerize", action)
        self.assertIn('ref == "refs/heads/main"', detector)
        self.assertIn('"pull_request"', detector)
        self.assertIn("changed_files", detector)

    def test_release_tag_creation_is_after_container_publishing(self):
        for repository in ("ai", "be", "fe"):
            path = (
                ROOT.parent
                / f"disease-prediction-{repository}-auto-release"
                / ".github/workflows/ci.yml"
            )
            document = yaml.safe_load(path.read_text())
            jobs = document["jobs"]
            self.assertEqual(jobs["release-tag"]["needs"], ["containerize"])
            self.assertEqual(jobs["ci"]["needs"][-1], "release-tag")
            self.assertIn(
                "needs.changes.outputs", jobs["ci"]["steps"][-1]["with"]["enabled"]
            )

    def test_preview_lock_is_separate_from_branch_release_locks(self):
        publisher = workflow("container.yml")["concurrency"]
        cleanup = workflow("preview-cleanup.yml")["jobs"]["cleanup"]["concurrency"]
        self.assertEqual(
            publisher["group"],
            "registry-${{ github.repository }}${{ github.event_name != 'pull_request' && (github.ref == 'refs/heads/main' && '-prod' || github.ref == 'refs/heads/develop' && '-dev' || '-other') || '' }}",
        )
        self.assertEqual(cleanup["group"], "registry-${{ github.repository }}")
        self.assertFalse(publisher["cancel-in-progress"])
        self.assertFalse(cleanup["cancel-in-progress"])
        self.assertEqual(publisher["queue"], "max")
        self.assertEqual(cleanup["queue"], "max")

    def test_queue_settings_use_supported_values(self):
        for path in (ROOT / ".github/workflows").glob("*.yml"):
            document = yaml.safe_load(path.read_text())
            groups = [document.get("concurrency", {})]
            groups.extend(
                job.get("concurrency", {}) for job in document["jobs"].values()
            )
            for group in groups:
                if not isinstance(group, dict) or "queue" not in group:
                    continue
                with self.subTest(workflow=path.name, group=group):
                    self.assertIn(group["queue"], {"single", "max"})
                    if group["queue"] == "max":
                        self.assertFalse(group.get("cancel-in-progress", False))

    def test_gitops_updates_only_after_branch_image_publication(self):
        job = workflow("container.yml")["jobs"]["update-gitops"]
        self.assertIn("github.event_name == 'push'", job["if"])
        self.assertIn("refs/heads/develop", job["if"])
        self.assertIn("refs/heads/main", job["if"])
        self.assertEqual(job["needs"], ["publish"])

    def test_refresh_is_serialized_and_publishes_after_packaged_smoke(self):
        document = workflow("owasp-refresh.yml")
        self.assertFalse(document["concurrency"]["cancel-in-progress"])
        steps = document["jobs"]["refresh"]["steps"]
        smoke = next(
            i
            for i, step in enumerate(steps)
            if step.get("with", {}).get("command") == "smoke"
        )
        publish = next(
            i
            for i, step in enumerate(steps)
            if step.get("name") == "Publish successful snapshot"
        )
        self.assertLess(smoke, publish)

    def test_scanner_base_and_schema_match(self):
        dockerfile = (ROOT / "scanner/Dockerfile").read_text()
        self.assertRegex(
            dockerfile.splitlines()[0],
            r"^FROM owasp/dependency-check:13\.0\.0@sha256:[0-9a-f]{64}$",
        )

    def test_database_cache_survives_failed_smoke(self):
        steps = workflow("owasp-refresh.yml")["jobs"]["refresh"]["steps"]
        refresh = next(i for i, step in enumerate(steps) if step.get("id") == "refresh")
        save = next(
            i
            for i, step in enumerate(steps)
            if step.get("uses", "").startswith("actions/cache/save@")
        )
        smoke = next(
            i
            for i, step in enumerate(steps)
            if step.get("with", {}).get("command") == "smoke"
        )
        self.assertLess(refresh, save)
        self.assertLess(save, smoke)
        self.assertIn("steps.refresh.outcome == 'success'", steps[save]["if"])

    def test_actions_are_immutable_and_checkout_does_not_persist_credentials(self):
        for path in [
            *(ROOT / ".github/workflows").glob("*.yml"),
            *(ROOT / "actions").glob("*/action.yml"),
        ]:
            document = yaml.safe_load(path.read_text())
            jobs = document.get("jobs", {}).values()
            steps = [step for job in jobs for step in job.get("steps", [])]
            steps += document.get("runs", {}).get("steps", [])
            for step in steps:
                uses = step.get("uses", "")
                if not uses or uses.startswith("./"):
                    continue
                with self.subTest(path=path, uses=uses):
                    self.assertRegex(uses, re.compile(r"@[0-9a-f]{40}$"))
                    if uses.startswith("actions/checkout@"):
                        self.assertFalse(step["with"]["persist-credentials"])


if __name__ == "__main__":
    unittest.main()
