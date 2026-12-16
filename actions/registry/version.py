"""Resolve immutable image tags and automatic production SemVer releases."""

import argparse
import json
import re
import subprocess
import xml.etree.ElementTree as ET
from pathlib import Path

CORE = r"(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)"
PRERELEASE_IDENTIFIER = r"(?:0|[1-9][0-9]*|[0-9A-Za-z-]*[A-Za-z-][0-9A-Za-z-]*)"
SEMVER = re.compile(
    rf"^{CORE}(?:-{PRERELEASE_IDENTIFIER}(?:\.{PRERELEASE_IDENTIFIER})*)?$"
)
STABLE_VERSION = re.compile(rf"^{CORE}$")
STABLE_TAG = re.compile(rf"^v({CORE})$")
SHA = re.compile(r"^[0-9a-f]{40}$")
NUMBER = re.compile(r"^(?:0|[1-9][0-9]*)$")
COMMIT = re.compile(
    r"^(?P<type>[a-zA-Z]+)(?:\((?P<scope>[^)]+)\))?(?P<breaking>!)?:\s+.+$"
)
NON_RELEASE_TYPES = {"build", "chore", "ci", "docs", "style", "test"}


def validate_version(value, *, stable=False):
    if not isinstance(value, str) or not SEMVER.fullmatch(value):
        raise ValueError("Version must use strict SemVer without build metadata")
    if stable and not STABLE_VERSION.fullmatch(value):
        raise ValueError("Version source must be a stable X.Y.Z version")
    return value


def read_version(path):
    source = Path(path)
    if source.name == "package.json":
        value = json.loads(source.read_text(encoding="utf-8")).get("version")
    elif source.name == "pom.xml":
        root = ET.parse(source).getroot()
        value = root.findtext("{*}version")
        if value is None:
            value = root.findtext("{*}parent/{*}version")
        if value and value.endswith("-SNAPSHOT"):
            value = value.removesuffix("-SNAPSHOT")
    else:
        value = source.read_text(encoding="utf-8").strip()
    return validate_version(value, stable=True)


def _git(*arguments):
    try:
        return subprocess.run(
            ["git", *arguments],
            check=True,
            text=True,
            capture_output=True,
        ).stdout.strip()
    except (OSError, subprocess.CalledProcessError) as error:
        raise ValueError("Could not read release history from Git") from error


def _version_tuple(version):
    return tuple(int(part) for part in version.split("."))


def release_tags():
    """Return stable vX.Y.Z tags, ordered from oldest to newest SemVer."""
    tags = []
    for tag in _git("tag", "--list", "v*").splitlines():
        match = STABLE_TAG.fullmatch(tag)
        if match:
            tags.append((match.group(1), tag))
    return sorted(tags, key=lambda item: _version_tuple(item[0]))


def latest_release(seed):
    tags = release_tags()
    return tags[-1] if tags else (validate_version(seed, stable=True), "")


def tag_commit(tag):
    if not tag:
        return ""
    return _git("rev-parse", f"{tag}^{{commit}}")


def version_tag_at_commit(sha):
    if not SHA.fullmatch(sha):
        return None
    matches = []
    for tag in _git("tag", "--points-at", sha).splitlines():
        match = STABLE_TAG.fullmatch(tag)
        if match:
            matches.append((match.group(1), tag))
    return max(matches, key=lambda item: _version_tuple(item[0])) if matches else None


def commits_between(base, head):
    if not SHA.fullmatch(base) or not SHA.fullmatch(head):
        raise ValueError("Release history requires full Git commit SHAs")
    messages = _git("log", "--no-merges", "--format=%B%x00", f"{base}..{head}")
    return [message.strip() for message in messages.split("\x00") if message.strip()]


def bump_level(messages):
    """Return the highest Conventional Commit bump found in a release range."""
    level = None
    ranks = {None: 0, "patch": 1, "minor": 2, "major": 3}
    for message in messages:
        subject, _, body = message.partition("\n")
        match = COMMIT.fullmatch(subject.strip())
        if "BREAKING CHANGE:" in body or (match and match.group("breaking")):
            candidate = "major"
        elif match is None:
            # Unknown commit titles still get a patch release so legacy or
            # merge-squash titles cannot silently leave production unchanged.
            candidate = "patch"
        else:
            kind = match.group("type").lower()
            scope = (match.group("scope") or "").lower()
            if kind == "feat":
                candidate = "minor"
            elif kind in {"fix", "perf", "refactor", "revert"}:
                candidate = "patch"
            elif kind in NON_RELEASE_TYPES:
                candidate = (
                    "patch"
                    if kind in {"chore", "build"}
                    and any(token in scope for token in ("dep", "runtime", "model"))
                    else None
                )
            else:
                candidate = "patch"
        if ranks[candidate] > ranks[level]:
            level = candidate
    return level


def increment_version(version, level):
    major, minor, patch = _version_tuple(validate_version(version, stable=True))
    if level == "major":
        return f"{major + 1}.0.0"
    if level == "minor":
        return f"{major}.{minor + 1}.0"
    if level == "patch":
        return f"{major}.{minor}.{patch + 1}"
    raise ValueError("Release bump must be major, minor, or patch")


def image_tag(version, event, *, ref, sha, run_id, run_attempt):
    validate_version(version, stable=True)
    if not SHA.fullmatch(sha):
        raise ValueError("GitHub commit SHA must contain 40 lowercase hex digits")
    if not NUMBER.fullmatch(run_id) or run_id == "0":
        raise ValueError("GitHub run ID must be a positive integer")
    if not NUMBER.fullmatch(run_attempt) or run_attempt == "0":
        raise ValueError("GitHub run attempt must be a positive integer")

    pull = event.get("pull_request")
    # SemVer forbids leading zeroes in numeric prerelease identifiers. A
    # hexadecimal SHA prefix can be all digits (and may start with 0), so
    # prefix the revision with a letter to keep the generated tag valid.
    revision = f"g{sha[:7]}"
    if pull:
        number = str(event.get("number", ""))
        if not NUMBER.fullmatch(number) or number == "0":
            raise ValueError("Pull request number must be a positive integer")
        head_sha = pull.get("head", {}).get("sha", "")
        if not SHA.fullmatch(head_sha):
            raise ValueError(
                "Pull request head SHA must contain 40 lowercase hex digits"
            )
        tag = f"{version}-pr.{number}.g{head_sha[:7]}.{run_id}.{run_attempt}"
    elif ref == "refs/heads/develop":
        tag = f"{version}-dev.{revision}.{run_id}.{run_attempt}"
    elif ref == "refs/heads/main":
        tag = version
    else:
        raise ValueError("Image publication requires develop, main, or an internal PR")

    temporary_tags = (
        tag + "-amd64",
        tag + "-arm64",
        f"{tag}-index.{run_id}.{run_attempt}",
    )
    for candidate in (tag, *temporary_tags):
        if len(candidate) > 128:
            raise ValueError("Resolved OCI image tag exceeds 128 characters")
        if not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9._-]{0,127}", candidate):
            raise ValueError("Resolved image tag is not OCI-compatible")
    return tag


def resolve(version_file, event, *, ref, sha, run_id, run_attempt):
    seed = read_version(version_file)
    current_version, latest_tag = latest_release(seed)
    release_version = ""
    release_tag = ""
    baseline_tag = ""
    baseline_sha = ""
    should_publish = "true"
    is_release_commit = "false"

    if ref == "refs/heads/main" and not event.get("pull_request"):
        tagged = version_tag_at_commit(sha)
        if tagged:
            current_version = tagged[0]
            is_release_commit = "true"
            should_publish = "false"
        else:
            event_before = event.get("before", "")
            if latest_tag:
                base_sha = tag_commit(latest_tag)
            elif event_before and SHA.fullmatch(event_before):
                base_sha = event_before
                baseline_sha = event_before
                baseline_tag = f"v{seed}"
            else:
                base_sha = ""

            if base_sha:
                try:
                    _git("merge-base", "--is-ancestor", base_sha, sha)
                except ValueError as error:
                    raise ValueError(
                        "Latest release tag or previous main commit is not an ancestor"
                    ) from error
                level = bump_level(commits_between(base_sha, sha))
                if level:
                    current_version = increment_version(current_version, level)
                    release_version = current_version
                    release_tag = f"v{current_version}"
                else:
                    should_publish = "false"
            else:
                should_publish = "false"

    tag = image_tag(
        current_version,
        event,
        ref=ref,
        sha=sha,
        run_id=run_id,
        run_attempt=run_attempt,
    )
    return {
        "version": current_version,
        "tag": tag,
        "release-version": release_version,
        "release-tag": release_tag,
        "baseline-tag": baseline_tag,
        "baseline-sha": baseline_sha,
        "should-publish": should_publish,
        "is-release-commit": is_release_commit,
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("version_file")
    parser.add_argument("--event-file", required=True)
    parser.add_argument("--ref", required=True)
    parser.add_argument("--sha", required=True)
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--run-attempt", required=True)
    arguments = parser.parse_args()

    event = json.loads(Path(arguments.event_file).read_text(encoding="utf-8"))
    result = resolve(
        arguments.version_file,
        event,
        ref=arguments.ref,
        sha=arguments.sha,
        run_id=arguments.run_id,
        run_attempt=arguments.run_attempt,
    )
    for key, value in result.items():
        print(f"{key}={value}")


if __name__ == "__main__":
    main()
