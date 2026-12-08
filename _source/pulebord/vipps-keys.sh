#!/bin/sh
# Stores the Vipps keys the julebord login uses as one SecureString in SSM (eu-north-1),
# /frostline/vipps-login, without putting them in a file, the shell history or the process list.
# Alexander runs this himself; Claude never sees the keys.
#
# The values: portal.vippsmobilepay.com > For developers > the Frostline sales unit > Show keys.
# Login must be on for that sales unit, with https://frostlinenorge.no/julebord as a redirect URI
# (README.md beside this file).
set -e
printf 'Merchant Serial Number (MSN): '; read -r MSN
printf 'Client ID: '; read -r CID
printf 'Client Secret (hidden): '; stty -echo; read -r SEC; stty echo; echo
printf 'Ocp-Apim-Subscription-Key, primary (hidden): '; stty -echo; read -r SUB; stty echo; echo
TMP=$(umask 077; mktemp)
trap 'rm -f "$TMP"' EXIT
MSN="$MSN" CID="$CID" SEC="$SEC" SUB="$SUB" python3 -c '
import json, os
print(json.dumps({"msn": os.environ["MSN"].strip(), "client_id": os.environ["CID"].strip(),
                  "client_secret": os.environ["SEC"].strip(), "subscription_key": os.environ["SUB"].strip()}))' > "$TMP"
aws ssm put-parameter --region eu-north-1 --name /frostline/vipps-login --type SecureString --overwrite \
  --value "file://$TMP" --query Version --output text >/dev/null
echo "Stored in /frostline/vipps-login. Tell Claude, which switches the login on (VIPPS=1 on the Lambda)."
