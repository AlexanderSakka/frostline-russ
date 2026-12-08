#!/bin/sh
# Ship lambda_function.py, ticket.py and ticket-head.jpg to the Lambda "frostline-pulebord" (eu-north-1). Code only: the
# environment (BUCKET, ADMIN_KEY, NOTIFY, SITE, CLOSES_AT, CLOSED) is left as it is.
set -e
cd "$(dirname "$0")"
ZIP=$(mktemp -d)/fn.zip
zip -q "$ZIP" lambda_function.py ticket.py ticket-head.jpg
aws lambda update-function-code --region eu-north-1 --function-name frostline-pulebord \
  --zip-file "fileb://$ZIP" --query '[FunctionName,LastUpdateStatus]' --output text
aws lambda wait function-updated-v2 --region eu-north-1 --function-name frostline-pulebord
rm -f "$ZIP"
curl -s https://cgjuyrmveyj4kgqodybvo3754y0nutdg.lambda-url.eu-north-1.on.aws/status; echo
