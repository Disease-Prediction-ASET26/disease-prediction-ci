# Disease Prediction CI

This repository contains the shared GitHub Actions workflows for the AI,
backend, and frontend repositories. Each application keeps its own commands in
`.github/workflows/ci.yml`.

See the [cross-repository DevOps overview](https://github.com/Disease-Prediction-ASET26/disease-prediction-docs/blob/main/devops/README.md)
for the system map. This repository remains the source for shared workflow
behavior and pinned versions.

## Application pipelines

The pipelines provide these stages: `workflow-lint`, `secret-scan`, `lint`,
`build`, `unit-test`, `integration-test`, `owasp`, `containerize`, and `scan`.
Each enabled container architecture is built and scanned on its own native runner.

| Repository | Enabled checks |
| ---------- | -------------- |
| AI | Workflow lint, Gitleaks, Ruff, Python compile check, pytest with coverage, Dependency-Check, pip-audit, container build and Trivy scan |
| Backend | Workflow lint, Gitleaks, Spotless, Maven package and tests, Dependency-Check, container build and Trivy scan |
| Frontend | Workflow lint, Gitleaks, ESLint, TypeScript/Vite build, Vitest unit and integration tests, npm audit, container build and Trivy scan |

Application workflows that select parallel image checks start image builds
alongside application checks. CI waits for every selected check to pass before
staging or publishing an image. The job log reports time
spent waiting for those checks. The resolve job also reports the delay after
the image workflow becomes eligible; that includes concurrency and runner
scheduling, so it is not a direct measurement of lock wait alone. Preview
publication remains part of the required `ci` check.

Image builds use `Dockerfile.dev` for `develop` and pull requests targeting
`develop`. They use `Dockerfile.prod` for `main` and pull requests targeting
`main`. Publication waits for the configured checks.

## Use the pipelines

1. Create a feature branch in the application repository.
2. Open an internal pull request to `develop`.
3. Open the **Actions** tab or the pull request checks.
4. Check the `ci` job summary for results and disabled stages.
5. Merge the pull request after the required checks pass. Promote `develop` to
   `main` with a pull request when a production release is ready.

The `ci` check fails if a required stage fails. Reports are uploaded as workflow
artifacts for three days. Workflows run after pushes to `develop` and `main`.
Fork pull request workflows are disabled.

On `develop`, workflow validation and secret scanning always run. The service
workflow selects lint, build, tests, dependency scans, and container builds from
the changed paths. Changes to a workflow file select every stage. Pushes to
`main` and pull requests targeting `main` select every configured stage. A
manual run also selects every configured stage.

## Dependency scanning

The AI and backend pipelines use OWASP Dependency-Check. The AI pipeline also
uses `pip-audit` to check resolved Python dependencies. The frontend pipeline
uses `npm audit`. The shared scan workflow applies the same advisory policy to
all three repositories.

Dependency-Check fails at CVSS 7 or higher, `pip-audit` fails on any advisory,
and `npm audit` fails on HIGH or CRITICAL advisories. Scanner errors fail the
job. Maven scans use Sonatype's current Central Search Solr API endpoint. The
credential-dependent OSS Index analyzer is disabled. A consumer may provide a
root-level `owasp-suppression.xml` for documented false positives. The shared
workflow forwards it beside the Python dependency list or Maven build artifact
before scanning.

Store temporary advisory exceptions in
[`actions/dependency-audit/exceptions.json`](actions/dependency-audit/exceptions.json).
Each entry must match one ecosystem, package, and advisory ID, include a reason,
and set an expiry date. The shared checker fails on expired or invalid entries
and on every unapproved finding. Remove an exception when its advisory is fixed
or withdrawn. For npm metavulnerabilities, the checker follows `via` dependency
chains to the direct advisory. Peer-dependency cycles are ignored while checking
those paths, but a cycle without an approved advisory remains blocked. Because
workflows use full commit pins, publish policy changes by updating the policy
action SHA in `dependency-scan.yml`, then update the shared workflow SHA in the
AI, backend, and frontend workflows. Do not use the
exception file for Dependency-Check CPE false positives; keep those in the
consumer's `owasp-suppression.xml`.

The shared updater refreshes the OWASP database every day at `03:17 UTC`. It
publishes a private GHCR snapshot only after the smoke test passes. A failed
update leaves the previous snapshot available. Each application scan uses its
own copy. A missing or more-than-48-hour-old snapshot fails the scan.

## Secret scanning

Each application and GitOps pipeline calls the shared Gitleaks workflow on pull
requests and pushes. It scans the commits introduced by that change, redacts
detected values from logs, and fails the pipeline when it finds a secret. On a
finding, the check prints the rule, file, line range, commit, and fingerprint;
it does not print the matched value or upload the raw report. The scanner does
not validate candidate credentials against provider APIs. GitHub secret
scanning remains responsible for scanning repository history. The Gitleaks
binary is pinned by version and SHA-256 checksum.

To run a normal refresh manually, open **Actions > Refresh OWASP snapshot** in
this repository. Select **Run workflow** on `main`. Leave `bootstrap` disabled
to reuse the existing snapshot.

## Container images

The shared workflow selects a dev or production Dockerfile from the target
branch. Backend and frontend deploy to Linux ARM64 on Oracle. The AI base image
builds Linux AMD64 for the Proxmox model runtime. The runtime workflow also
builds AMD64. Check each application workflow for its selected platforms. Each
enabled platform is scanned before it is staged. CI verifies
the staged image digest and publishes an image index only after all selected
checks pass. The full HIGH and CRITICAL report is retained as a workflow
artifact. Trivy scans once for the full report and once for the gate: fixed
HIGH or CRITICAL findings block publication, while unfixed findings remain in
the report. If a platform build fails, rerun all jobs so all platform images
come from the same workflow attempt.

For an application using the selectable-platform publisher, verify the target
node and base image support another architecture before enabling it. In the
application `ci.yml`, change `architectures` to
`amd64,arm64`. For AI, also add `arm64` in the platform selection step in
`publish-model-runtime.yml`. Run both platform builds and verify the image index
before deploying. The shared publisher accepts either platform or both. Its
preview cleanup lock still serializes preview publication and cleanup.

The frontend `package.json`, backend root Maven `pom.xml`, and AI `VERSION` file
provide the initial stable SemVer seed. After that, CI calculates each
production version from Conventional Commit messages since the latest `vX.Y.Z`
Git tag. Use `feat` for a minor release, `fix`, `perf`, `refactor`,
`chore(deps)`, `chore(model)`, or `chore(runtime)` for a patch release, and `!`
or a `BREAKING CHANGE:` footer for a major release. `docs`, `ci`, `test`,
`style`, and ordinary `chore` commits do not create a production release.
Unrecognized commit subjects use a patch release so a code change cannot
silently keep the previous image version. No package,
POM, or `VERSION` edit is needed for routine releases.

When CI first creates production version tags, it creates `v<seed>` at the
previous main commit to mark the version already deployed. After a later image
is published, CI creates `vX.Y.Z` at the release commit. The backend and frontend
create this tag only after their GitOps update succeeds. These tags are
immutable. If a main change has no release commit, CI runs the full checks but
does not publish an image or update GitOps.

The shared workflow publishes `X.Y.Z` on `main`,
`X.Y.Z-dev.g<short-sha>.<run>.<attempt>` on `develop`, and
`X.Y.Z-pr.<number>.g<short-sha>.<run>.<attempt>` for internal PR previews.
The `g` prefix keeps numeric Git SHA prefixes valid as strict SemVer
prerelease identifiers.
OCI image tags do not support SemVer `+build` metadata. The workflow exposes
the raw SHA-256 digest and a complete `package:tag@sha256:digest` reference.
The backend and frontend pipelines use that complete reference for their
Oracle GitOps updates. After a successful push to `develop` or `main`, CI opens
or updates a GitOps pull request with the published reference for dev or prod,
respectively. CI waits for GitOps validation and secret scanning, verifies the
single image change, and merges the pull request so Argo CD can sync it. If
checks fail or time out, the pull request stays open for review. CI checks the
current GitOps main ref, refreshes the pull request when needed, and repeats its
checks. After a successful merge, CI deletes the update branch when it still
points to the merged commit. GitOps `main` must require both checks and an
up-to-date branch, without a bot bypass, to prevent a concurrent main update
from bypassing validation. CI also waits briefly if GitHub is still calculating
mergeability and reports the GitHub error when merging fails. The workflow needs
a GitHub App installed only on `disease-prediction-gitops`, with Contents and
Pull requests write access;
the calling repositories must provide `GITOPS_CLIENT_ID` (the app Client ID) and
`GITOPS_APP_PRIVATE_KEY` (the complete PEM key) as Actions secrets. CI does not push image changes
directly to the GitOps `main` branch. The AI model-runtime release has a
separate digest update because its deployable image is produced by the reviewed
model release workflow, not the normal AI base-image build.

| Build | Private GHCR package | Published tags |
| ----- | -------------------- | -------------- |
| Internal PR | `ghcr.io/disease-prediction-aset26/<repo>-pr` | `X.Y.Z-pr.<number>.g<short-sha>.<run>.<attempt>` and `pr-<number>` |
| `develop` | `ghcr.io/disease-prediction-aset26/<repo>-dev` | `X.Y.Z-dev.g<short-sha>.<run>.<attempt>` and `develop` |
| `main` | `ghcr.io/disease-prediction-aset26/<repo>` | Stable `X.Y.Z` and `main` |

The publisher also creates architecture and index candidate tags while it
assembles the image index. Do not deploy those temporary tags or the
moving `develop`, `main`, or `pr-<number>` aliases. Deploy the complete
`package:tag@sha256:digest` reference shown in the job output. Existing
digest-only GitOps refs migrate to this form at their next normal image update.
Preview cleanup runs when an internal PR closes and each day at `03:47 UTC`.
It recognizes both the current SemVer preview format and the legacy preview
format, and keeps the current index and its platform images together. The
preview package needs
**Admin** access for its application repository to delete image versions.
The publisher retries a push twice (three attempts total) when GHCR reports
`unknown blob`.
Production and dev packages are not cleaned automatically.
Preview publication and cleanup share a lock. Dev and production releases use
separate locks so preview activity cannot cancel or delay a release. Each lock
queues up to 100 waiting runs. A release skips publication if its source branch
has moved.

The local, dev, and production Compose environments are documented in the
[`disease-prediction-docker` repository](https://github.com/Disease-Prediction-ASET26/disease-prediction-docker).

## Shared workflows

| Workflow                                                     | Purpose                                         |
| ------------------------------------------------------------ | ----------------------------------------------- |
| [secret-scan.yml](.github/workflows/secret-scan.yml)          | Find secrets in commits introduced by a change. |
| [dependency-scan.yml](.github/workflows/dependency-scan.yml) | Scan npm, Python, and Maven dependencies.        |
| [owasp-refresh.yml](.github/workflows/owasp-refresh.yml)     | Update and publish the OWASP database snapshot. |
| [container.yml](.github/workflows/container.yml)             | Select, build, scan, and publish a dev or production image. |
| [preview-cleanup.yml](.github/workflows/preview-cleanup.yml) | Remove outdated PR preview images.              |
| [validate.yml](.github/workflows/validate.yml)               | Check shared workflows and Python tools.        |

GitHub Actions stay pinned to full commit SHAs, with the matching SemVer release
in each `uses` comment and in [TOOL-VERSIONS.md](TOOL-VERSIONS.md). Container
tools use a version tag plus a digest where the registry supports that form.
Downloaded executables use a version and checksum. Dependabot checks the GitHub
Actions and scanner image every other Monday at 09:00 Europe/Bucharest. Repositories
with a `develop` branch target version-update pull requests there. GitHub still targets
security-update pull requests at the default branch. See [TOOL-VERSIONS.md](TOOL-VERSIONS.md)
for the pinned versions.

## Check changes to this repository

Use Python 3.13 and the tool versions in [TOOL-VERSIONS.md](TOOL-VERSIONS.md).
Run these commands before opening a PR:

```sh
ruff check --isolated actions tests
ruff format --check --isolated actions tests
python -m unittest discover -s tests -v
actionlint -ignore '^unexpected key "queue" for "concurrency" section\.' .github/workflows/*.yml
```

The pinned actionlint version does not yet recognize GitHub's `concurrency.queue`
setting. The ignore rule only skips that specific unsupported-key message.
