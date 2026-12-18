"""Wait for the calling run's selected checks before staging an image."""

import json
import os
import re
import time
import urllib.request


def result(jobs, required):
    latest = {}
    for job in jobs:
        name = job.get("name")
        if name in required and (name not in latest or job["id"] > latest[name]["id"]):
            latest[name] = job
    pending = []
    for name in required:
        job = latest.get(name)
        if not job or job.get("status") != "completed":
            pending.append(name)
        elif job.get("conclusion") != "success":
            raise ValueError(f"Required job {name} ended with {job.get('conclusion')}")
    return pending


def fetch_jobs():
    repository = os.environ["GITHUB_REPOSITORY"]
    run = os.environ["GITHUB_RUN_ID"]
    if (
        not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repository)
        or not run.isdigit()
    ):
        raise ValueError("Invalid run identity")
    jobs = []
    page = 1
    while True:
        request = urllib.request.Request(
            f"https://api.github.com/repos/{repository}/actions/runs/{run}/jobs?filter=latest&per_page=100&page={page}",
            headers={
                "Authorization": "Bearer " + os.environ["GH_TOKEN"],
                "Accept": "application/vnd.github+json",
                "X-GitHub-Api-Version": "2022-11-28",
            },
        )
        with urllib.request.urlopen(request, timeout=30) as response:
            batch = json.load(response)["jobs"]
        jobs.extend(batch)
        if len(batch) < 100:
            break
        page += 1
    return jobs


def main():
    required = json.loads(os.environ["REQUIRED_JOBS"])
    if not isinstance(required, list) or not all(
        isinstance(n, str) and n for n in required
    ):
        raise ValueError("Required jobs must be a JSON array of job names")
    if len(set(required)) != len(required):
        raise ValueError("Required job names must be unique")
    if not required:
        return
    deadline = time.monotonic() + 1800
    started = time.monotonic()
    while time.monotonic() < deadline:
        jobs = fetch_jobs()
        pending = result(jobs, required)
        if not pending:
            print(
                f"Required jobs passed; image publication waited {time.monotonic() - started:.0f}s."
            )
            return
        print("Waiting for: " + ", ".join(pending), flush=True)
        time.sleep(10)
    raise TimeoutError("Timed out waiting for required jobs: " + ", ".join(pending))


if __name__ == "__main__":
    main()
