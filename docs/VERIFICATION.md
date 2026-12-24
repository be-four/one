# Verification report — ONE 1.1.0 (Vercel migration)

The previous AWS deployment was never activated. The 1.0.0 source is retained on the archive/aws-1.0.0 branch.

- Same-origin FastAPI entrypoint, static HTML/CSS/JavaScript and all eight role-specific portals retained.
- 91 API operations independently enumerated; non-public operations rejected unauthenticated synthetic requests.
- Local test suite covers scoped role access, transactional storage, school approval, password change, attendance, timetables, exams/results, finances, library, communications, and security.
- Additional regression tests cover PostgreSQL adapter encryption requirements, Vercel build-time import without database credentials, fail-closed runtime initialization, concurrent first requests and HTTPS origin checking.
- PostgreSQL atomicity and concurrent bootstrap integration tests require an explicitly disposable one_test database. They are skipped when ONE_TEST_PG_DSN is absent; local PostgreSQL socket creation was blocked by the test environment.

## Acceptance before real school use

The hosted instance is a personal synthetic-data pilot, not a production-certified records system. Verify the actual deployed health/readiness URLs, assets, login and session security. Validate all role workflows in an isolated database, load-test realistic class sizes, complete school privacy/security and retention reviews, and rehearse backups and restores before admitting real student information. Vercel Hobby is non-commercial.
