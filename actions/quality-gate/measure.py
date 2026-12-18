"""Measure scheduling delay before the reusable image workflow starts."""

import datetime
import os

from wait import fetch_jobs


def main():
    jobs = fetch_jobs()
    ready = max(
        (j for j in jobs if j["name"] == os.environ["READY_JOB"]), key=lambda j: j["id"]
    )
    resolve = max(
        (j for j in jobs if j["name"] == "containerize / scan / resolve"),
        key=lambda j: j["id"],
    )
    completed = datetime.datetime.fromisoformat(ready["completed_at"])
    started = datetime.datetime.fromisoformat(resolve["started_at"])
    seconds = (started - completed).total_seconds()
    if seconds < 0:
        raise ValueError("Image resolver started before its prerequisite finished")
    message = f"Image workflow scheduling delay after {ready['name']}: {seconds:.0f}s (includes concurrency and runner scheduling)."
    print(message)
    with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as summary:
        print(message, file=summary)


if __name__ == "__main__":
    main()
