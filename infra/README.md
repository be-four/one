# ONE deployment on Vercel (Hobby pilot)

ONE uses one same-origin FastAPI Vercel Function plus public browser assets and a persistent PostgreSQL database. No AWS account, infrastructure templates or paid deployment resources are required. Local development retains SQLite.

**Important:** Vercel Hobby is intended for personal, non-commercial use. This configuration is suitable for the owner's personal/synthetic pilot. Confirm the current Vercel terms and the database provider's limits before using it commercially or with real student records. Do not choose a paid upgrade or add real records without a school-approved processing, security and retention review.

## 1. Prepare a persistent database

In the Vercel Marketplace, select Neon Postgres and its free tier or link an existing compatible PostgreSQL database. Create a separate database for preview testing, and store only synthetic records until approval. Connect the project's Production environment to the intended production database. Preview and Development must not share production credentials. If a second database is not provisioned, disable preview deployments.

Set `DATABASE_URL` to the provider's pooled connection string, with TLS enabled (`sslmode=require`). Many providers also expose `POSTGRES_URL`; ONE accepts that as a fallback. Do not embed either in client JavaScript, logs or Git. If the database is missing in Vercel, ONE fails closed rather than using a temporary filesystem.

## 2. Import the project

1. Open https://vercel.com/new and import the authorized GitHub repository `be-four/one`.
2. Select the FastAPI framework preset, repository root, Python 3.12 and default Fluid Compute settings.
3. Leave build command, install command and output directory at the framework defaults. The repository's `app.py`, `pyproject.toml`, `.python-version` and `vercel.json` define the entrypoint and function settings.
4. Set the environment variables below before deployment. Use the sensitive option for database credentials. The initial admin password can use an encrypted, owner-revealable Vercel variable solely for first login; remove it after rotation. Never publish administrator credentials.

| Variable | Purpose |
|---|---|
| `DATABASE_URL` or `POSTGRES_URL` | Required persistent PostgreSQL connection URL for Vercel; use pooled TLS connection. |
| `ONE_ADMIN_USERNAME` | Initial platform administrator username. |
| `ONE_ADMIN_PASSWORD` | Initial administrator password, at least 12 characters; first login requires changing it. |
| `ONE_ADMIN_NAME` | Optional administrator display name. |
| `ONE_PUBLIC_ORIGIN` | Optional exact deployed HTTPS origin, if required by auth policy; set separately for previews or omit for host-bound validation. |
| `ONE_SESSION_SECONDS` | Optional session duration; leave default unless reviewed. |

The browser never receives these values. The bootstrap account is initialized only once for an empty database; changing the environment password does not overwrite an existing credential. Remove the temporary bootstrap password from production settings once verified setup is complete, then redeploy. Store the replacement privately.

## 3. Verify a preview first

- Open `/health/live` and `/health/ready`: both should return HTTP 200 JSON.
- Check the root, login, registration, every portal role, fonts and JS modules, and confirm security headers.
- Create a synthetic registration, approve it, verify the temporary credential appears once, register school staff, change passwords, test every role with appropriate permissions, and verify persistence across a fresh function process.
- Check logs for failures but never log student records, raw credentials or session cookies.
- Verify preview database separation, cookie Secure/HttpOnly/SameSite handling and negative cross-role / cross-site tests.
- Promote to production only after the above checks pass.

Optional local Vercel CLI workflow (requires legitimate authenticated account access):

```bash
npx vercel@latest link
npx vercel@latest dev
npx vercel@latest deploy
# After reviewing the preview and explicit authorization for promotion:
npx vercel@latest deploy --prod
```

A deployment URL alone is not evidence of a working database. Confirm the readiness route and an authenticated pilot flow on the deployed instance.

## 4. Limits and operational notes

Vercel Hobby and Neon Free have quotas and plan/usage policies; verify current terms before launch. This project sets a 30-second function limit and a 2 MiB request-body limit, with no cron, paid feature, cross-region service or long-running worker. Static assets are eligible for CDN promotion and server-side fallback. Exports/large data may need pagination and capacity monitoring before real-school use.

- [Vercel FastAPI deployment guide](https://vercel.com/docs/frameworks/backend/fastapi)
- [Vercel Hobby plan](https://vercel.com/docs/plans/hobby)
- [Vercel function limitations](https://vercel.com/docs/functions/limitations)
- [Neon pricing and plan information](https://neon.com/pricing)
