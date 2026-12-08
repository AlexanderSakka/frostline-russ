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
`assets/julebord-og.jpg` (1200x630: the tagline over the white snow-capped title) with the title
"\"Årets aller aller siste happening.\" Frostlines julebord". The image is `og-card.html` here,
screenshotted at 1200x630; after changing it, bump the `?v=` on `og:image` in `julebord.html` and
`pulebord.html`. Messenger keeps an old preview for a while: Facebook's Sharing Debugger
(developers.facebook.com/tools/debug, "Scrape again") refreshes it.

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

Change one without touching the others (the call replaces the whole environment, so read it
first):

    aws lambda get-function-configuration --region eu-north-1 --function-name frostline-pulebord --query Environment

## Changing the code

`./deploy.sh` here zips `lambda_function.py` and ships it (code only, the environment stays), then
calls `/status`. The page changes go live with a normal commit and push of this repo.

## Removing a sign-up

    aws s3 rm s3://frostline-pulebord/reg/<slug>.json

That leaves a delete marker; the old versions stay until deleted with `delete-object --version-id`.
