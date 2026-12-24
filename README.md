# ONE 1.3.0 — School Operations Studio

A browser-first school management system built for approved Indian schools with school-scoped accounts and plans. ONE provides separate permission-scoped staff, student and guardian portals, a real FastAPI backend, persistent storage, and a Vercel serverless deployment path.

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
| Student | Dedicated student portal, own classes, exams, results, assignments, notices, meetings and moderated class chatrooms. |
| Parent/guardian | Linked child's permitted records, published results, fee/library views and private appointments. |

The web frontend is HTML, CSS and JavaScript modules. Core font families are Inter, Manrope and Roboto; motion is decorative, respects reduced-motion preference, and uses locally hosted assets. The application server is Python FastAPI. Local mode uses SQLite; Vercel deployment uses persistent PostgreSQL (Neon-compatible), scoped queries, transactions and conditional revision checks. One Vercel FastAPI Function serves the API under the same HTTPS origin as the frontend.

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

## Deploy on Vercel

See the [Vercel deployment runbook](infra/README.md). Use the FastAPI framework preset with Python 3.12 and a separate persistent PostgreSQL database through the provider's free tier. Configure sensitive database and bootstrap secrets in Vercel Environment Variables before deploying. Verify an isolated preview first. Vercel Hobby is for personal, non-commercial projects; use synthetic pilot records until provider terms and school requirements have been reviewed.

No AWS deployment is required. A missing persistent database in Vercel must cause data requests and readiness to fail, not silently store school records on ephemeral disk.

## Architecture and constraints

```
 Mobile / desktop browser (same origin, secure cookie)
                  |
     Vercel HTTPS routing / CDN
                  |
             FastAPI Vercel Function
                  |
  Tenant-scoped data store + role and record authorization
       |                    |
  SQLite (local)      PostgreSQL (production)
```

Every role is enforced by the backend, not merely by hidden buttons. Session cookies are opaque, HttpOnly, SameSite Strict, and secure on Vercel. Mutations require a custom same-origin header; sensitive credentials are hashed with scrypt. Store mutations support optimistic revision checking and transactions with audit metadata. Production data never relies on Vercel's ephemeral filesystem.

The application uses tenant-scoped school records, school-wide plan entitlements and verified registration payments; existing pilot schools retain access. The study year, board, class/section and assessment configuration must be set by the school. Do not represent application-generated internal reports as government board certificates.

- [Indian school requirements and privacy design](docs/INDIA-SCHOOL-DESIGN.md)
- [School billing and plan setup](docs/BILLING.md)
- [Deployment runbook](infra/README.md)
- [Security and production checklist](docs/SECURITY.md)
- [UI design](docs/UI.md)

## License

Original ONE source is provided to the repository owner; no public redistribution license has been selected yet. Bundled fonts/libraries retain their own licenses and notices. No private school data, passwords or deployment credentials belong in this repository.
