# ONE school-wide enrollment plans

One registration payment is associated with the **institution**, not its pupils,
guardians or employees. A successful payment is necessary for a new paid
application to be approved, but never automatically creates an active school.
The platform administrator reviews the submitted institution identity. Existing
approved pilot schools retain their original access.

| Plan | One-time registration price | Pupils | Classes | Staff | Logical records allowance |
|---|---:|---:|---:|---:|---:|
| Starter | ₹5 | 50 | 5 | 10 | 10 MiB |
| Essential | ₹10 | 250 | 15 | 30 | 50 MiB |
| Premium | ₹20 | 1,000 | 40 | 100 | 150 MiB |

Starter includes school administration, academics and announcements. Essential
adds exams/results and finance/library. Premium adds private class chat and
scheduled online classes/parent meetings. Roles still restrict access to their
assigned records. The quotas are server-enforced counts and logical UTF-8 record
bytes, not separate Neon databases, guaranteed physical capacity or unlimited
hosting. Audit/session/internal indexes are excluded. The provider's overall
storage/compute quotas are separate. Archived records count until actually
removed according to school policy.

## Razorpay setup (owner only)

This implements the **real Razorpay Standard Payment Links API**, not an
embedded card form. Checkout opens the official provider-hosted HTTPS link.
No card, UPI PIN, OTP or payment credentials are collected by ONE.

The Vercel Hobby project currently has placeholder variables. Replace them
privately only in the project Environment Variables settings:
  
- `RAZORPAY_KEY_ID`: merchant key identifier.
- `RAZORPAY_KEY_SECRET`: merchant API secret; sensitive.
- `RAZORPAY_WEBHOOK_SECRET`: independent randomly generated webhook verification secret; sensitive.
- `ONE_PAYMENT_MODE`: off / test / live; default off.
- `ONE_COMMERCIAL_DEPLOYMENT`: must remain 0 on Hobby. Live requires explicitly authorized compliant commercial hosting.

The Vercel Hobby terms limit use to personal or non-commercial purposes. The
Hobby deployment must not accept actual paid school registrations. No upgrade,
paid transaction, live credential, or charge is part of this release.

After suitable hosting is authorized, verify merchant activation, supported
payment options, account settlement and refund workflow. Configure the Razorpay
webhook URL to the deployed origin's `/api/billing/webhook` and select
`payment_link.paid`, `payment_link.partially_paid`, `payment_link.cancelled`,
`payment_link.expired`. Set the same webhook secret privately. Deploy new
environment variables and verify the real provider response before launch.
Never use a successful redirect or screenshot as payment proof.

Implementation: registration-specific random recovery token (hash persisted),
stable provider reference, atomic duplicate guard, provider-side fetch and
capture/amount/currency/reference/order validation, exclusive payment claim,
signed raw-body webhook and deduplication. Link creation errors fail closed;
do not pay again if a result is ambiguous. No automatic refunds; support and
verified refund handling must be arranged before charging a real institution.
Payments are for ONE enrollment, not for the school's own fee ledger.

Official references:
- https://razorpay.com/docs/api/payments/payment-links/create-standard/
- https://razorpay.com/docs/api/payments/payment-links/fetch-all-standard/
- https://razorpay.com/docs/api/payments/payment-links/fetch-id-standard/
- https://razorpay.com/docs/api/payments/fetch-with-id/
- https://razorpay.com/docs/webhooks/validate-test/
- https://vercel.com/legal/terms

## Test mode isolation

The server can run in Razorpay Test mode using test credentials without charging real money. The explicit native test registration flow asserts the expected payment mode before creating an application, opening checkout or polling status. Test-approved schools are marked as test institutions and cannot sign in when the server is off or in live mode. Use fictional institution details only; test records and duplicate-identity reservations are not automatically converted or deleted.

The independent webhook HMAC secret belongs in both Vercel and the Razorpay **Test** webhook configuration. Test checkout also verifies capture by fetching the provider status on demand, so it does not trust a browser success message. No merchant credentials belong in the APK or Git repository.
