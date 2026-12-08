#!/usr/bin/env bash
set -euo pipefail

workspace="${1:?Usage: bash delete-google-connection.sh WORKSPACE EMAIL}"
email="${2:?Pass your Jarvis login email as the second argument}"
region="${REGION:-eu-west-1}"

pool_id="$(TF_WORKSPACE="$workspace" terraform -chdir=infra output -raw cognito_user_pool_id)"
sub="$(aws cognito-idp admin-get-user \
  --region "$region" \
  --user-pool-id "$pool_id" \
  --username "$email" \
  --query 'UserAttributes[?Name==`sub`].Value | [0]' \
  --output text --no-cli-pager)"

if [[ -z "$sub" || "$sub" == "None" ]]; then
  printf 'No Cognito sub found for %s\n' "$email" >&2
  exit 1
fi

table="jarvis-dynamodb"
if [[ "$workspace" != "main" ]]; then
  table="$table-$workspace"
fi

key="$(printf '{"pk":{"S":"U#%s"},"sk":{"S":"INT#google"}}' "$sub")"
aws dynamodb delete-item \
  --region "$region" \
  --table-name "$table" \
  --key "$key" \
  --condition-expression 'attribute_exists(pk)' \
  --no-cli-pager

printf 'Deleted U#%s / INT#google from %s\n' "$sub" "$table"