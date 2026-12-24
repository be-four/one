# ONE — School Operations Studio

A browser-first school management system built for the workflow of a single approved Indian school. ONE provides separate permission-scoped staff, student and guardian portals, a real FastAPI backend, persistent storage, and an AWS serverless deployment path.

> **Pilot software, not a certified school records platform.** Use synthetic data until the school has established its data-processing basis, verified parent/guardian relationships where required, approved retention and backup policy, and completed a security and accessibility review. Never upload Aadhaar or unnecessary identity documents.

## What is implemented

| Role | Portal |
|---|---|
| Platform administrator | Review school applications, approve/reject, create/recover principal account, suspend/reactivate institution access. No default access to student records. |
| Principal | School configuration, class/subject setup, staff assignment, student records, attendance, examination publishing, finance/library oversight and communication. |
| Class teacher | Assigned class roster, attendance, timetable, assignments and permitted assessment workflows. |
| Subject teacher | Assigned class/subject timetable, assignments, online exams and marks. |
| Fees officer | Institute fee schedules, dues, payments and receipts. |
| Librarian | Catalog, accession, issue/return and overdue records. |
| Student | Own profile, permitted classes, exams, published results and relevant notices/meetings. |
| Parent/guardian | Linked child's permitted records, published results, fee/library views and private appointments. |

The web frontend is HTML, CSS and JavaScript modules. Core font families are Inter, Manrope and Roboto; motion is decorative, respects reduced-motion preference, and uses locally hosted assets. The application server is Python FastAPI. Local mode uses SQLite; AWS mode uses DynamoDB, strongly consistent scoped queries and conditional updates. API Gateway serves the frontend and API under one HTTPS origin.

Online classes and meetings are scheduled inside ONE and join through school-specified HTTPS meeting links. A native video-conferencing server, payment gateway, government portal integration, SMS delivery, and biometric monitoring are deliberately not provided in this pilot.

## Quick start (local)

Python 3.12 recommended:

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements-dev.txt
export ONE_DB=./data/one.db
export ONE_ADMIN_USERNAME=one-admin
read -rs -p "Choose initial admin password (at least 12 characters): " ONE_ADMIN_PASSWORD
export ONE_ADMIN_PASSWORD
uvicorn backend.app.main:app --host 127.0.0.1 --port 8000
```

Open http://127.0.0.1:8000/ in a browser. The admin password is used only to bootstrap an empty store. It should not be committed. Sign in as platform admin, submit a school registration in the public form, approve it, and securely deliver the one-time principal credential to the verified recipient. On first login a temporary password must be changed. Create classrooms/subjects/students, then allocate staff permissions and linked student/guardian accounts.

For a clean test run, use a disposable SQLite database. Test data must be synthetic.

```bash
pytest -q
```

## Deploy on AWS

See [infra/README.md](infra/README.md). Our minimal deployment uses AWS Lambda Python 3.12, API Gateway HTTP API, encrypted DynamoDB, Secrets Manager, private S3 artifact storage and 14-day CloudWatch logs. No hardcoded or public administrator password. Launch from authenticated AWS CloudShell:

```bash
git clone https://github.com/be-four/one.git
cd one
AWS_REGION=ap-south-1 bash infra/deploy.sh
```

Review the account/region and accept the explicit deployment prompt. It may use credits or incur charges; configure budgets and review Free plan eligibility first.

## Architecture and constraints

```
 Mobile / desktop browser (same origin, secure cookie)
                  |
     API Gateway HTTP API (AWS)
                  |
             FastAPI / Lambda
                  |
  Tenant-scoped data store + role and record authorization
       |                    |
  SQLite (local)      DynamoDB (production)
```

Every role is enforced by the backend, not merely by hidden buttons. Session cookies are opaque, HttpOnly, SameSite Strict, and secure on AWS. Mutations require a custom same-origin header; sensitive credentials are hashed with scrypt. Store mutations support optimistic revision checking and transactions with audit metadata. Production data never relies on Lambda's ephemeral filesystem.

The application is designed for one school with a tenant-scoped storage model for future controlled expansion. The study year, board, class/section and assessment configuration must be set by the school. Do not represent application-generated internal reports as government board certificates.

- [Indian school requirements and privacy design](docs/INDIA-SCHOOL-DESIGN.md)
- [Deployment runbook](infra/README.md)
- [Security and production checklist](docs/SECURITY.md)
- [UI design](docs/UI.md)

## License

Original ONE source is provided to the repository owner; no public redistribution license has been selected yet. Bundled fonts/libraries retain their own licenses and notices. No private school data, passwords or deployment credentials belong in this repository.
