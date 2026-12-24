#!/usr/bin/env bash
# Run in authenticated AWS CloudShell or local AWS CLI session. This CREATES resources.
set -Eeuo pipefail
cd "$(dirname "$0")/.."
region="${AWS_REGION:-${AWS_DEFAULT_REGION:-ap-south-1}}"
stack="${ONE_STACK_NAME:-one-school}"
account="$(aws sts get-caller-identity --query Account --output text)"
bucket="${ONE_ARTIFACT_BUCKET:-one-school-artifacts-${account}-${region}}"
printf 'Deploying %s in AWS account %s, region %s. DynamoDB, Lambda, API Gateway, Secrets Manager and S3 may incur costs.\n' "$stack" "$account" "$region"
if [[ "${ONE_DEPLOY_APPROVED:-}" != yes ]]; then
  read -r -p 'Type DEPLOY to confirm: ' approved
  [[ "$approved" == DEPLOY ]] || exit 1
fi
mkdir -p .one-deploy
build="$(mktemp -d -p "$PWD/.one-deploy" package.XXXXXX)"
printf 'Building Lambda bundle in %s\n' "$build"
python3 -m pip install --disable-pip-version-check --no-compile --platform manylinux2014_x86_64 --implementation cp --python-version 3.12 --only-binary=:all: --target "$build" -r requirements.lock
cp -R backend web "$build/"
find "$build" -type d -name __pycache__ -prune -exec sh -c 'for p do find "$p" -type f -name "*.pyc" -delete; done' sh {} +
archive="$PWD/.one-deploy/one-$(date +%Y%m%d%H%M%S).zip"
python3 - "$build" "$archive" <<'PY'
import sys, zipfile, pathlib
root=pathlib.Path(sys.argv[1])
with zipfile.ZipFile(sys.argv[2],"w",zipfile.ZIP_DEFLATED,compresslevel=6) as z:
    for p in sorted(root.rglob("*")):
        if p.is_file() and not ("__pycache__" in p.parts or p.suffix==".pyc"):
            z.write(p,p.relative_to(root))
PY
checksum="$(sha256sum "$archive" | cut -d' ' -f1)"
if ! aws s3api head-bucket --bucket "$bucket" --expected-bucket-owner "$account" --region "$region" >/dev/null 2>&1; then
  if [[ "$region" == us-east-1 ]]; then
    aws s3api create-bucket --bucket "$bucket" --region "$region"
  else
    aws s3api create-bucket --bucket "$bucket" --region "$region" --create-bucket-configuration LocationConstraint="$region"
  fi
fi
aws s3api put-public-access-block --bucket "$bucket" --expected-bucket-owner "$account" --public-access-block-configuration BlockPublicAcls=true,IgnorePublicAcls=true,BlockPublicPolicy=true,RestrictPublicBuckets=true
aws s3api put-bucket-encryption --bucket "$bucket" --expected-bucket-owner "$account" --server-side-encryption-configuration '{"Rules":[{"ApplyServerSideEncryptionByDefault":{"SSEAlgorithm":"AES256"}}]}'
key="one/releases/${checksum}.zip"
aws s3 cp "$archive" "s3://$bucket/$key" --region "$region" --only-show-errors --sse AES256
aws cloudformation deploy --region "$region" --stack-name "$stack" --template-file infra/template.yaml --capabilities CAPABILITY_IAM --no-fail-on-empty-changeset --parameter-overrides ArtifactBucket="$bucket" ArtifactKey="$key" AdminUsername="${ONE_ADMIN_USERNAME:-one-admin}" EnablePointInTimeRecovery="${ONE_ENABLE_PITR:-false}" RequestRateLimit="${ONE_REQUEST_RATE_LIMIT:-10}"
aws cloudformation describe-stacks --region "$region" --stack-name "$stack" --query 'Stacks[0].Outputs' --output table
url="$(aws cloudformation describe-stacks --region "$region" --stack-name "$stack" --query 'Stacks[0].Outputs[?OutputKey==`Website`].OutputValue|[0]' --output text)"
curl --fail --silent --show-error --retry 3 "${url%/}/health/ready"
printf '\nLive: %s\nRetrieve initial admin password privately from Secrets Manager in this region. Never post it in chat or GitHub.\n' "$url"
