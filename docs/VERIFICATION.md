# Verification report — ONE 1.0.0

Local synthetic verification completed December 24, 2026.

- **31 Python tests passed**: storage integrity and concurrent school approval; cookie authentication, forced password change and access scopes; class and pupil isolation; attendance and simultaneous timetable reservation; examination scheduling, private question-key handling, withdrawal/transfer scope, bounded valid submission retry, grading and publication; fee ledger precision and receipt correction; library circulation; announcement and private parent appointment scope.
- Integrated tests exercised the real composed FastAPI application and independent login sessions across all eight roles, including school registration/approval, classes, students, staff, attendance, exams/results, fees/library, security headers and session invalidation.
- Simulated AWS API Gateway v2 events through Mangum verified health and login cookie transport.
- All backend and JavaScript module syntax checks passed; SVG assets parse; local ASGI entry pages and static resources returned HTTP 200.
- CloudFormation/SAM template passed cfn-lint for ap-south-1.
- Dependency checks passed, with two upstream test-library deprecation warnings (no failing tests).
- Independent review identified and fixed active exam question disclosure after a transfer/withdrawal, missing form POST fallback, and contention from invalid/duplicate exam submission attempts.

## Not verified
- Actual AWS resources and live DynamoDB unless a separate deployment report confirms them.
- Mobile/desktop visual screenshots: local Chromium launcher had no executable; permitted download returned HTTP 403, so visual raster QA was not performed.
- Real school data, production load/concurrency, native video conferencing, production penetration test, or compliance certification.

Use the pilot with synthetic records until the school has completed privacy, security, backup, and operational acceptance.
