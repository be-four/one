# Security and production checklist

## Boundaries
- Platform admin has registration/account lifecycle controls; school principal is responsible for school records. Teachers are scoped to assigned classes/subjects. Fees and library roles see only operationally necessary data.
- Verify all access decisions server-side; never use JS route selection as authorization.
- Passwords are not retrievable; temporary passwords displayed only on creation/reset, and require change. Use a private delivery channel after verifying the recipient. Do not commit or paste secrets.
- Cookie sessions expire and are revoked on security changes; use HTTPS exclusively beyond loopback.
- School data store is encrypted on AWS, scoped, and separate from source and build artifacts. CloudWatch logs should never include credentials, child records or exam answers.
- Use a least-privilege AWS execution role; no AWS credentials on client. AWS root MFA and operator MFA recommended. MFA for ONE accounts must be added or an appropriate identity provider integrated before sensitive production use.

## Before real school enrollment
1. Complete independent threat modeling and penetration testing, including account lockout, CSRF, privilege escalation and scope isolation.
2. Configure production backup/PITR; perform restore rehearsal and document retention/legal requirements. Establish privacy rights handling, guardian verification and data-processing notices.
3. Load-test realistic class sizes, attendance and simultaneous exam submissions; monitor API throttling and DynamoDB costs. A single school may outgrow pilot assumptions.
4. Verify accessible mobile workflows and export/print reports with assigned staff. Validate assessment and attendance rules with the school's education board.
5. Enable monitored incident response, update dependency lock, rotate administrator credentials, and define a responsible support contact.
6. Use synthetic data until the school explicitly approves onboarding. No automatic messaging, payment processing or native video calls are performed.

## Reporting
If you identify a vulnerability, contact the institutional administrator privately rather than posting student information or credentials in a public issue. Do not test against live school records without authorization.
