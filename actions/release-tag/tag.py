"""Create immutable stable SemVer refs after a production image is published."""

import json
import os
import re
import sys
import urllib.error
import urllib.request

VERSION = re.compile(r"^(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)$")
SHA = re.compile(r"^[0-9a-f]{40}$")


class GitHub:
    def __init__(self, repository, token, api_url):
        if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repository):
            raise ValueError("Invalid repository")
        self.repository = repository
        self.base_url = api_url.rstrip("/")
        self.token = token

    def request(self, path, *, method="GET", body=None):
        data = json.dumps(body).encode() if body is not None else None
        request = urllib.request.Request(
            f"{self.base_url}/repos/{self.repository}{path}",
            data=data,
            method=method,
            headers={
                "Accept": "application/vnd.github+json",
                "Authorization": f"Bearer {self.token}",
                "Content-Type": "application/json",
                "X-GitHub-Api-Version": "2022-11-28",
            },
        )
        with urllib.request.urlopen(request, timeout=30) as response:
            payload = response.read()
            return json.loads(payload) if payload else None

    def ref_commit(self, tag):
        try:
            reference = self.request(f"/git/ref/tags/{tag}")
        except urllib.error.HTTPError as error:
            if error.code == 404:
                return None
            raise
        target = reference["object"]
        if target["type"] == "tag":
            target = self.request(f"/git/tags/{target['sha']}")["object"]
        if target["type"] != "commit":
            raise ValueError(f"Tag {tag} does not point to a commit")
        return target["sha"]

    def ensure_tag(self, tag, sha):
        current = self.ref_commit(tag)
        if current == sha:
            print(f"Tag {tag} already points to {sha}.")
            return
        if current is not None:
            raise ValueError(f"Tag {tag} already points to a different commit")
        try:
            self.request(
                "/git/refs",
                method="POST",
                body={"ref": f"refs/tags/{tag}", "sha": sha},
            )
        except urllib.error.HTTPError as error:
            if error.code not in {409, 422} or self.ref_commit(tag) != sha:
                raise
        print(f"Created tag {tag} at {sha}.")


def create_tags(api, *, release_tag, baseline_tag, baseline_sha):
    if release_tag and not (
        release_tag.startswith("v") and VERSION.fullmatch(release_tag[1:])
    ):
        raise ValueError("Release tag must use vX.Y.Z")
    if baseline_tag and not (
        baseline_tag.startswith("v") and VERSION.fullmatch(baseline_tag[1:])
    ):
        raise ValueError("Baseline tag must use vX.Y.Z")
    if baseline_tag:
        if not SHA.fullmatch(baseline_sha):
            raise ValueError("Baseline tag requires a full commit SHA")
        api.ensure_tag(baseline_tag, baseline_sha)
    elif baseline_sha:
        raise ValueError("Baseline SHA requires a baseline tag")
    if release_tag:
        if not SHA.fullmatch(os.environ.get("GITHUB_SHA", "")):
            raise ValueError("Release tag requires a full GitHub commit SHA")
        api.ensure_tag(release_tag, os.environ["GITHUB_SHA"])


def main():
    if len(sys.argv) != 4:
        raise SystemExit("Usage: tag.py RELEASE_TAG BASELINE_TAG BASELINE_SHA")
    token = os.environ.get("GITHUB_TOKEN", "")
    if not token:
        raise SystemExit("GITHUB_TOKEN is required to create release tags")
    api = GitHub(
        os.environ["GITHUB_REPOSITORY"],
        token,
        os.environ.get("GITHUB_API_URL", "https://api.github.com"),
    )
    try:
        create_tags(
            api,
            release_tag=sys.argv[1],
            baseline_tag=sys.argv[2],
            baseline_sha=sys.argv[3],
        )
    except (ValueError, KeyError, urllib.error.HTTPError) as error:
        raise SystemExit(str(error)) from error


if __name__ == "__main__":
    main()
