# API access and security review

Anyone can look up rates or check whether the API is running. Managing the
service, running imports, or accessing the database and secrets requires
permission. This page also records the security checks performed on the project.

All current [API endpoints](api.md) are intentionally public over HTTPS.
Cloud Run skips the Invoker IAM check for the API service. The runtime uses
its own read-only PostgreSQL login, and access to the database, secrets,
ingestion job, and deployment remains subject to their respective permissions.

## November 30, 2026 review

Reviewed November 30, 2026 before pushing the security update.

- The tracked-file secret scan found only documented local/test passwords and
  example placeholders. No production credentials were identified. A separate
  high-confidence credential-pattern scan of reachable Git history found none.
  These checks are not a guarantee that every possible secret format is detected.
- The dependency audit identified known advisories in Starlette 0.46.2. Updated
  FastAPI and Starlette together and regenerated the exact runtime lock file.
  The updated lock file passed `pip-audit` with no known vulnerabilities reported
  at review time. Advisory coverage changes over time.
- Bandit reviewed application and original pipeline code. Two findings were
  reviewed and narrowly annotated: binding to all interfaces is required inside
  Cloud Run, and non-cryptographic randomness is used only for retry jitter.
- The runtime container uses a non-root user. Its build context excludes secrets,
  local data, editor settings, tests, and the disposable local-user SQL script.
- Database requests bind query parameters. Runtime roles are separate, the API
  has reporting-only grants, and credentials are supplied through Secret Manager.

CI now audits the pinned runtime dependencies and runs Bandit in addition to the
existing tests and Docker build. The local secret audit is not a CI secret scanner.
The updated application passed 84 tests plus 13 subtests against a disposable
local PostgreSQL instance. At the time of the review, an anonymous readiness
request returned HTTP 403 under the earlier access policy.

This review does not audit live cloud IAM policies, private local files, or the
container operating-system packages. Enable/check Artifact Registry image
vulnerability scanning separately. Cloud Run remains on its existing image until
the owner builds a new image and manually updates the API service and ingestion
job. Pushing this commit does not deploy the patched dependencies.

Upstream [Starlette security advisories](https://github.com/Kludex/starlette/security/advisories)
provide the affected versions and remediation details.
