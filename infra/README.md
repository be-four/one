# AWS deployment

ONE uses Lambda + HTTP API Gateway, persistent DynamoDB and a generated bootstrap password in Secrets Manager. The frontend and API are same-origin, avoiding insecure cross-origin cookie setup. No always-running server, NAT gateway, or RDS instance is required. Deployment creates billable resources; verify Free plan eligibility and remaining credits first, and set an AWS Budget alert.

## Deploy from AWS CloudShell
1. Sign in to the intended AWS account and region and open CloudShell. Verify the account with `aws sts get-caller-identity`.
2. Clone the source, review it, then run:
   ```bash
   git clone https://github.com/be-four/one.git
   cd one
   AWS_REGION=ap-south-1 bash infra/deploy.sh
   ```
3. Confirm the explicit deployment prompt. The script packages Python dependencies for Lambda Python 3.12, creates a private encrypted artifact bucket in your account if needed, and deploys the template. The public URL is in stack outputs (Website).
4. Open Secrets Manager using the **BootstrapSecretArn** reference in the stack outputs. Retrieve the generated password privately and sign in as the displayed AdminLogin. Change this password immediately. Normal staff credentials are created via the principal portal.
5. Test with synthetic data only. Before enrolling actual students, enable point-in-time recovery (`ONE_ENABLE_PITR=true`), configure a school-specific privacy notice, verify guardian processing basis, and review IAM, backup/recovery, security and account policies.

This is a small-school initial configuration. API Gateway throttling defaults to 10 req/s per route, with a burst of 20; tune after load tests. Lambda uses 512 MB and 25s timeout. Logs retain 14 days. No external meeting provider is provisioned: school staff can add secure meeting links. AWS usage and Secrets Manager may cost money, even with credits.

## Cleanup and safeguards
Do not delete live school data or secrets. The CloudFormation table and bootstrap secret have Retain policies; test-stack cleanup requires reviewing and deleting these retained resources and any private artifacts separately when authorized. The deployment script never removes prior data. The password is not included in outputs or code.

## Alternate frontend
AWS Amplify can later host the static website, but requires an intentional same-origin proxy or carefully designed secure cross-origin auth. Do not deploy raw private API credentials to browser JavaScript.
