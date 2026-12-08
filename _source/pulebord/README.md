# Julebord påmelding

frostlinenorge.no/julebord is where one person per russ group signs the group up for "Årets absolutt
aller siste happening, Frostlines julebord": the group's dekknavn, a contact person (name, e-mail, phone) and the list of people coming, one name
per line. The contact gets a confirmation e-mail with the list and an "Endre listen" link that
opens the form filled in, so names can be added or taken off later. Each group can sign up once;
the same name again (case, spaces and æøå ignored) is refused with a pointer to the DM.

Frostline sees every sign-up at frostlinenorge.no/julebord-liste (search, every name, CSV for
Excel), and a copy of each sign-up and change goes to post@frostlinenorge.no.

Built 2026-12-08 as "Pulebord" at /pulebord and renamed the same day (Alexander): the party is
Frostlines julebord and the group field says Dekknavn. `pulebord.html` and `pulebord-liste.html` now
only forward to the new addresses, keeping the #fragment. The AWS names below and this folder still
say pulebord; nobody outside sees them. Both pages are written by hand, not by `build.py`, and like `personvern.html`
they are in no menu, not in `sitemap.xml`, and `noindex`: the link goes out in DMs.

When the link is sent in Messenger, iMessage or Snapchat, the preview shows
`assets/julefest-og.jpg` (was julebord-og.jpg, kept with the same picture for old cached previews) (1200x630: the tagline over the white snow-capped title) with the title
"\"Årets aller aller siste happening.\" Frostlines julefest". The image is `og-card.html` here,
screenshotted at 1200x630; after changing it, bump the `?v=` on `og:image` in `julebord.html` and
`pulebord.html`. Messenger keeps an old preview for a while: Facebook's Sharing Debugger
(developers.facebook.com/tools/debug, "Scrape again") refreshes it.

The FROSTLINES / JULEFEST title on the page is a picture, `assets/julefest-title.png`, not live SVG:
iPhones (Safari's engine, which every in-app browser uses) smeared the FROSTLINES line of the SVG
into a white block. Its source is `title.html` here; after changing it run
`python3.14 _source/pulebord/render-title.py` and bump the `?v=` on the image in `julebord.html`.

## Pieces

- `julebord.html`, `julebord-liste.html` at the repo root: the form and the list. Each has the
  Lambda's URL in `var API`.
- `lambda_function.py` here: the backend, the Lambda **frostline-pulebord** (eu-north-1,
  python3.13, arm64, stdlib and boto3 only), behind the Function URL
  `https://cgjuyrmveyj4kgqodybvo3754y0nutdg.lambda-url.eu-north-1.on.aws`. Its routes are listed at
  the top of the file. CORS is set on the URL config (frostlinenorge.no, www, and the local
  preview at 127.0.0.1:8765 and localhost:8765), not in the code.
- S3 bucket **frostline-pulebord**, private, versioned: one JSON file per group at
  `reg/<slug>.json`. An edit overwrites it, and the version before stays in the bucket.
- IAM role **frostline-pulebord-role**: read and write `reg/*` in that bucket, read the one SSM
  parameter below, CloudWatch logs.
- E-mail goes out from post@frostlinenorge.no ("Frostline") over the mailbox's own SMTP
  (mail.frostlinenorge.no:465), the same way `~/skole/scripts/send-post.py` sends. The password
  is the SecureString parameter **/frostline/post-smtp-password** in SSM Parameter Store
  (eu-north-1). Alexander puts it there from his Keychain himself; Claude never handles it:

      aws ssm put-parameter --region eu-north-1 --name /frostline/post-smtp-password --type SecureString --overwrite --value "$(security find-generic-password -s frostline-post -a post@frostlinenorge.no -w)"

  Run it again after the mailbox password changes. Without it, sign-ups are still saved and the
  page tells the person the e-mail did not go out.
- The list key: the Lambda's `ADMIN_KEY` and the Keychain item `frostline-pulebord-admin`. Open
  the list on this Mac with

      open "https://frostlinenorge.no/julebord-liste#$(security find-generic-password -s frostline-pulebord-admin -a admin -w)"

  The browser keeps the key after that, and the address bar drops it. On another device, paste
  the key in the Nøkkel field once.

## Settings (Lambda environment)

- `NOTIFY`: who gets the copy of each sign-up, comma-separated. Default post@frostlinenorge.no.
- `CLOSES_AT`: an ISO time such as `2027-04-20T23:59:00+02:00`; after it the form says
  "Påmeldingen er stengt" and new sign-ups and edits are refused. `CLOSED=1` closes it at once.
- `BUCKET`, `SITE`, `ADMIN_KEY`.
- `VIPPS`: `1` puts the Vipps login in front of a new sign-up (below). Unset, the form works without it.
  `VIPPS_PARAM` (default `/frostline/vipps-login`) and `VIPPS_BASE` (default `https://api.vipps.no`;
  `https://apitest.vipps.no` with test keys) rarely need changing.

Change one without touching the others (the call replaces the whole environment, so read it
first):

    aws lambda get-function-configuration --region eu-north-1 --function-name frostline-pulebord --query Environment

## Vipps login

Asked for on 2026-12-08: whoever signs a group up logs in with Vipps first, and the contact's name
and phone come from Vipps (verified, and locked on the form); the e-mail is still typed. The Vipps
login on the Shopify stores is the Shopify app and cannot be borrowed by this page, so the page
uses the Vipps Login API directly with the Frostline sales unit's own keys.

How it runs: the page asks the Lambda for the Vipps address (`GET /vipps/start`, a signed `state`),
Vipps sends the browser back to `https://frostlinenorge.no/julebord?code=...&state=...`, the page
checks the state against the one it kept and posts both to `POST /vipps/login`, and the Lambda swaps
the code for the person's name and phone (`openid name phoneNumber`) and returns a signed pass
(6 hours). `POST /pamelding` then refuses a sign-up without a good pass and takes the name and
phone from it, whatever the page sent; the record gets `"vipps": {"sub", "at"}`. Edits through
the e-mail link need no Vipps, and a Vipps-verified name and phone cannot be changed there.
What was typed survives the trip to Vipps (sessionStorage). The passes are signed with a key made
from `ADMIN_KEY`, so there is no extra secret.

To switch it on (Alexander, in this order):

1. portal.vippsmobilepay.com > For developers > the Frostline sales unit > Set up login (or
   Activate Login) > Settings > Edit: add the redirect URI `https://frostlinenorge.no/julebord`
   exactly (no slash at the end), keep client_secret_basic (the Lambda sends Basic auth), Save.
   No localhost URI: the Lambda always sends Vipps back to SITE/julebord.
2. In Terminal: `sh ~/frostline-russ/_source/pulebord/vipps-keys.sh`, and paste the MSN, Client ID,
   Client Secret and subscription key from Show keys on the same sales unit. They go straight into
   the SSM SecureString `/frostline/vipps-login`, which the Lambda's role may read.
3. Set `VIPPS=1` on the Lambda (read the environment first, as above, and send it back whole).

To switch it off again, remove `VIPPS` from the environment.

## Changing the code

`./deploy.sh` here zips `lambda_function.py` and ships it (code only, the environment stays), then
calls `/status`. The page changes go live with a normal commit and push of this repo.

## Removing a sign-up

    aws s3 rm s3://frostline-pulebord/reg/<slug>.json

That leaves a delete marker; the old versions stay until deleted with `delete-object --version-id`.
