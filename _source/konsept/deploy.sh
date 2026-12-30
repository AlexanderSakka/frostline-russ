#!/bin/sh
# Ship lambda_function.py and teams.py to the Lambda "frostline-konsept" (eu-north-1). The first run also makes what it needs:
# the private bucket, the role, the function and its Function URL, and writes that URL into the two pages.
# Later runs change the code only; the environment (LIST_KEY, CLOSES_AT, CLOSED) is left as it is.
set -eu
cd "$(dirname "$0")"
export AWS_REGION=eu-north-1 AWS_PAGER=""
NAME=frostline-konsept
ACCOUNT=$(aws sts get-caller-identity --query Account --output text)
TMP=$(mktemp -d); trap 'rm -rf "$TMP"' EXIT
zip -q "$TMP/fn.zip" lambda_function.py teams.py

if aws lambda get-function --function-name $NAME >/dev/null 2>&1; then
  aws lambda update-function-code --function-name $NAME --zip-file "fileb://$TMP/fn.zip" >/dev/null
else
  if ! aws s3api head-bucket --bucket $NAME 2>/dev/null; then
    aws s3api create-bucket --bucket $NAME --create-bucket-configuration LocationConstraint=$AWS_REGION >/dev/null
  fi
  aws s3api put-public-access-block --bucket $NAME --public-access-block-configuration \
    BlockPublicAcls=true,IgnorePublicAcls=true,BlockPublicPolicy=true,RestrictPublicBuckets=true
  aws s3api put-bucket-versioning --bucket $NAME --versioning-configuration Status=Enabled

  if ! aws iam get-role --role-name $NAME-role >/dev/null 2>&1; then
    aws iam create-role --role-name $NAME-role --assume-role-policy-document \
      '{"Version":"2012-10-17","Statement":[{"Effect":"Allow","Principal":{"Service":"lambda.amazonaws.com"},"Action":"sts:AssumeRole"}]}' >/dev/null
  fi
  aws iam attach-role-policy --role-name $NAME-role \
    --policy-arn arn:aws:iam::aws:policy/service-role/AWSLambdaBasicExecutionRole
  cat > "$TMP/policy.json" <<JSON
{"Version":"2012-10-17","Statement":[
 {"Effect":"Allow","Action":["s3:GetObject","s3:PutObject"],"Resource":"arn:aws:s3:::$NAME/p/*"},
 {"Effect":"Allow","Action":"s3:ListBucket","Resource":"arn:aws:s3:::$NAME"},
 {"Effect":"Allow","Action":"ssm:GetParameter","Resource":"arn:aws:ssm:$AWS_REGION:$ACCOUNT:parameter/frostline/vipps-login"},
 {"Effect":"Allow","Action":"kms:Decrypt","Resource":"*","Condition":{"StringEquals":{"kms:ViaService":"ssm.$AWS_REGION.amazonaws.com"}}}]}
JSON
  aws iam put-role-policy --role-name $NAME-role --policy-name konsept-data --policy-document "file://$TMP/policy.json"
  sleep 12   # a new role takes a moment before Lambda may use it

  # ADMIN_KEY signs the Vipps state; LIST_KEY opens the list and goes from the Keychain through a private temp file
  (umask 077; printf '{"Variables":{"ADMIN_KEY":"%s","LIST_KEY":"%s"}}' "$(openssl rand -hex 32)" \
    "$(security find-generic-password -s frostline-konsept-admin -a admin -w)" > "$TMP/env.json")
  aws lambda create-function --function-name $NAME --runtime python3.13 --architectures arm64 \
    --handler lambda_function.lambda_handler --role "arn:aws:iam::$ACCOUNT:role/$NAME-role" \
    --memory-size 1769 --timeout 30 --environment "file://$TMP/env.json" --zip-file "fileb://$TMP/fn.zip" >/dev/null
  aws lambda wait function-active-v2 --function-name $NAME
fi
aws lambda wait function-updated-v2 --function-name $NAME

if ! aws lambda get-function-url-config --function-name $NAME >/dev/null 2>&1; then
  aws lambda create-function-url-config --function-name $NAME --auth-type NONE --cors \
    '{"AllowOrigins":["https://frostlinenorge.no","https://www.frostlinenorge.no"],"AllowMethods":["GET","POST"],"AllowHeaders":["content-type","authorization"],"MaxAge":3600}' >/dev/null
  aws lambda add-permission --function-name $NAME --statement-id url --principal '*' \
    --action lambda:InvokeFunctionUrl --function-url-auth-type NONE >/dev/null
  aws lambda add-permission --function-name $NAME --statement-id url-invoke --principal '*' \
    --action lambda:InvokeFunction --invoked-via-function-url >/dev/null
fi
URL=$(aws lambda get-function-url-config --function-name $NAME --query FunctionUrl --output text)
URL=${URL%/}
sed -i '' "s#var API='[^']*'#var API='$URL'#" ../../konsept.html ../../konsept-liste.html
echo "$URL"
curl -sS --retry 5 --retry-all-errors --fail "$URL/status"; echo
