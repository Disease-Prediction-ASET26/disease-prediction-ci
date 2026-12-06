"""Select application CI stages from the changed files in a GitHub event."""

import fnmatch
import json
import os
import re
import subprocess
from pathlib import Path

SHA = re.compile(r"^[0-9a-f]{40}$")


def changed_files(event, event_name):
    if event_name == "pull_request":
        pull = event.get("pull_request", {})
        base = pull.get("base", {}).get("sha", "")
        head = pull.get("head", {}).get("sha", "")
    elif event_name == "push":
        base = event.get("before", "")
        head = event.get("after", "")
    else:
        return None

    if not SHA.fullmatch(base) or not SHA.fullmatch(head):
        return None
    result = subprocess.run(
        ["git", "diff", "--no-renames", "--name-only", "-z", base, head],
        check=False,
        capture_output=True,
    )
    if result.returncode:
        return None
    return [
        path.decode("utf-8", errors="surrogateescape")
        for path in result.stdout.split(b"\x00")
        if path
    ]


def selected(config, files, force_all):
    checks = config.get("checks")
    if not isinstance(checks, dict) or not checks:
        raise ValueError("Config must define a non-empty checks object")
    all_patterns = config.get("all", [])
    if not isinstance(all_patterns, list) or not all(
        isinstance(pattern, str) for pattern in all_patterns
    ):
        raise ValueError("Config all rules must be a list of path patterns")
    for name, patterns in checks.items():
        if not isinstance(name, str) or not re.fullmatch(r"[a-z_]+", name):
            raise ValueError("Check names must use lowercase letters and underscores")
        if not isinstance(patterns, list) or not all(
            isinstance(pattern, str) for pattern in patterns
        ):
            raise ValueError(f"Path rules for {name} must be a list")
    excluded = config.get("exclude", {})
    if not isinstance(excluded, dict):
        raise TypeError("Config exclude rules must be an object")
    for name, patterns in excluded.items():
        if (
            name not in checks
            or not isinstance(patterns, list)
            or not all(isinstance(pattern, str) for pattern in patterns)
        ):
            raise ValueError(
                f"Exclude rules for {name} must be a list of path patterns"
            )

    if force_all or files is None:
        return {name: True for name in checks}

    if any(
        fnmatch.fnmatchcase(path, pattern) for path in files for pattern in all_patterns
    ):
        return {name: True for name in checks}

    return {
        name: any(
            fnmatch.fnmatchcase(path, pattern)
            for path in files
            for pattern in patterns
            if not any(
                fnmatch.fnmatchcase(path, excluded_pattern)
                for excluded_pattern in excluded.get(name, [])
            )
        )
        for name, patterns in checks.items()
    }


def force_all(event, event_name, ref):
    return (
        event_name == "workflow_dispatch"
        or ref == "refs/heads/main"
        or (
            event_name == "pull_request"
            and event.get("pull_request", {}).get("base", {}).get("ref") == "main"
        )
    )


def main():
    event = json.loads(Path(os.environ["EVENT_FILE"]).read_text(encoding="utf-8"))
    config = json.loads(os.environ["CHANGE_CONFIG"])
    files = changed_files(event, os.environ["EVENT_NAME"])
    checks = selected(
        config,
        files,
        force_all(event, os.environ["EVENT_NAME"], os.environ["GITHUB_REF"]),
    )
    if files is None:
        print(
            "::warning::Could not calculate the changed-file range; enabling all application checks."
        )
    elif not files and not force_all(
        event, os.environ["EVENT_NAME"], os.environ["GITHUB_REF"]
    ):
        print(
            "::notice::No files changed in the event range; only shared checks will run."
        )
    print(
        "\n".join(
            f"{name}={'true' if enabled else 'false'}"
            for name, enabled in checks.items()
        )
    )


if __name__ == "__main__":
    main()
