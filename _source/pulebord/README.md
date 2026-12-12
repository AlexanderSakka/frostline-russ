# Julefest påmelding

frostlinenorge.no/julefest (`julefest.html`) is where everyone signs themselves up for
Frostlines julefest, "Årets aller aller siste happening.": they log in with Vipps, which gives their
name and phone, and type their group and e-mail. One sign-up per person: logging in again shows it,
and "Endre billetten" changes the group or the e-mail. The person gets a confirmation e-mail.

Since the evening of 2026-12-08 the sign-up is a **free ticket** that people need to get in
(Alexander). Since 2026-12-09 every text says "billett", never "gratisbillett": the sign-up card
says "Få din billett" over the Vipps button, the form's button says "Få billett", and both carry the
note that places are few and only those 100 % sure should sign up (Alexander, 2026-12-11; hidden for
someone changing a ticket they have). The
done card is headed "Din billett" over "Du trenger billetten for å komme inn." and shows the ticket's QR code and number, and the e-mail carries the QR code and a PDF
ticket (`Frostlines-julefest-billett.pdf`). See "Tickets and the door" below.

The group is free text with the groups already signed up offered as suggestions. It is matched to
an existing group by its slug (case, spaces and æøå ignored) and saved in that group's spelling, so
"bomba", "BOMBA" and "Bomba" are one group; a group typed all in lowercase gets a capital first letter.

Per person since the evening of 2026-12-08 (Alexander). Before that one contact signed up a whole
group with a list of names; those group sign-ups are still in the bucket (`reg/`) and the list page
shows them in their own section, "Gruppelister fra før". Old "Endre listen" links in their e-mails
now just open the page.

Frostline sees everyone at frostlinenorge.no/julebord-liste: grouped by group, name, phone, e-mail,
search, CSV for Excel. post@frostlinenorge.no gets no e-mail per person (there could be hundreds)
unless `NOTIFY_EACH=1` is set (below).

Built 2026-12-08 as "Pulebord" at /pulebord and renamed the same day (Alexander): the party is
Frostlines julebord and the group field says Dekknavn. `pulebord.html` and `pulebord-liste.html` now
only forward to the new addresses, keeping the #fragment. The AWS names below and this folder still
say pulebord; nobody outside sees them. Both pages are written by hand, not by `build.py`, and like `personvern.html`
they are in no menu, not in `sitemap.xml`, and `noindex`: the link goes out in DMs.

The page moved from /julebord to /julefest on the evening of 2026-12-08. `julebord.html` now only
forwards to /julefest with the query and #fragment, and must stay: `https://frostlinenorge.no/julebord`
is the redirect URI registered with Vipps, so every Vipps login comes back through it. To drop it,
add `https://frostlinenorge.no/julefest` as a redirect URI in the Vipps portal first, then change
`VIPPS_REDIRECT` in the Lambda.

When the link is sent in Messenger, iMessage or Snapchat, the preview shows
`assets/julefest-og.jpg` (was julebord-og.jpg, kept with the same picture for old cached previews) (1200x630: the tagline over the white snow-capped title) with the title
"\"Årets aller aller siste happening.\" Frostlines julefest". The image is `og-card.html` here,
rendered by `python3.14 _source/pulebord/render-og.py`, which prints the new `?v=` for `og:image` in
`julefest.html`, `julebord.html` and `pulebord.html`.

The place is **Brambanis vei 2** (1337 Sandvika; Alexander, 2026-12-08; it said "Sandvika" before). It
is in four places, change them together: the line under the title in `julefest.html` (a Google Maps
link), `og:description` in the three pages, `og-card.html` (then render-og.py), and `WHEN` in
`lambda_function.py` (the e-mail and the PDF ticket; then deploy.sh). Messenger keeps an old preview for a while: Facebook's Sharing Debugger
(developers.facebook.com/tools/debug, "Scrape again") refreshes it.

The FROSTLINES / JULEFEST title on the page is a picture, `assets/julefest-title.png`, not live SVG:
iPhones (Safari's engine, which every in-app browser uses) smeared the FROSTLINES line of the SVG
into a white block. Its source is `title.html` here; after changing it run
`python3.14 _source/pulebord/render-title.py` and bump the `?v=` on the image in `julefest.html`.

## Tickets and the door

- A ticket's QR code holds `https://frostlinenorge.no/billett#<token>`: the token is the person's
  id and a signature made with a key derived from `ADMIN_KEY`. **A new ADMIN_KEY makes every ticket
  sent so far invalid**, so do not change it before the party.
- The ticket number (like `R5SL-MV5R`, from the person's id) is on the ticket, the page and the
  list, and the list's search finds it: for when a code will not scan.
- At the door: open the list once on each door phone in Safari with the key (the `open` command
  below, or paste the key in the Nøkkel field, or under "Dørvakt" on the billett page). Then scan
  tickets with the phone's own camera: the code opens /billett, which calls `POST /sjekk` and shows
  **GYLDIG** (green, checked in now), **BRUKT** (orange, checked in before, with the time) or
  **UGYLDIG** (red). A phone without the key only sees "Billett, Frostlines julefest".
- The check-in is the `checked_in` time in the person's file; the list shows "Inne" and counts
  them, and the CSV has it. Changing the group or e-mail later keeps it. To undo one, edit or
  remove `checked_in` in their `p/<id>.json`.
- `ticket.py` here draws the QR code (its own encoder, standard library only; checked against
  macOS's QR reader for versions 1 to 23) and the PDF (written by hand, standard Helvetica). The
  title at the top of the PDF is `ticket-head.jpg`, made from the page title by
  `python3.14 _source/pulebord/render-ticket-head.py`; run it and `./deploy.sh` after the title changes.

## 1000 tickets, and a lot of traffic (2026-12-11)

- **MAX_TICKETS = 1000** (Alexander; the env MAX_TICKETS overrides it). The count is the files under `p/`,
  read just before each new sign-up is saved, so two people in the same split second could make it 1001.
  When it is reached the page says "Alle billettene er tatt"; people with a ticket can still log in,
  see it and change it. Deleting a person's file frees the place.
- **Group names** are empty objects `reg/names/<slug>/<spelling in base64url>`, listed in one call. Before,
  every login read every sign-up, which would have hit the 25 s timeout at about 1000 people. To take a
  group off the suggestions, delete its object.
- **E-mail is the bottleneck.** domene.no sends 100 an hour for the domain, queues the next 100, drops the
  rest, and blocks the mailbox for an hour after more than 5 undeliverable ones
  (domene.no/klient, "Masseutsendelser"). So at most MAIL_PER_HOUR (90) go out, counted as the files under
  `p/` saved in the last hour. Anyone over that sees the ticket on the page at once with "Vi sender
  billetten til … litt senere", has `"mailed": ""` in the file, and gets it from `send_waiting`, run every
  10 minutes by the EventBridge rule **frostline-pulebord-mail** (turn it off after the party:
  `aws events disable-rule --region eu-north-1 --name frostline-pulebord-mail`). `"mailed"` is the time it
  was sent, "refused" for an address the server turned down, and missing on files from before this.
- **The Lambda** has 1769 MB (one full CPU) and a 60 s timeout, set on the function, not in deploy.sh.
  The account allows 400 at once, shared with ftmerch; no throttles in the 14 days before.
- The page itself is static on GitHub Pages' CDN, about 170 KB a visit. Its calls try again by themselves
  when the backend is busy (429) or, where doing it twice is safe, when a call is lost.

## Each group's own link (2026-12-12)

Alexander: every group gets its own page for inviting, it must be clear in the sign-up that the link
is theirs, the address is a random string so it is not easy to pass on, and the group's logo shows
(or its name, when there is no logo). Later the same day: no "Denne lenken er for", a thicker name,
and where there is a logo only the logo, except Baboobshka (a logo with no name in it). The name is the group's (Tivoli, Abra), not the school's or the
contact's.

- The link is `https://frostlinenorge.no/julefest?g=<token>`, 10 random letters and digits. The page
  asks `/status?g=` for the group, shows its logo (or its name in thick Graduate when it has none) on
  top of the Vipps step and the form, the name under the logo only for a group set `named`, and leaves out the Gruppe field: the group is set, not typed. The token
  rides in the signed Vipps state, so the login comes back to the same group even in another browser.
  An unknown or replaced token just opens the plain page.
- The plain /julefest still works as before (type the group). A typed name whose slug is a linked
  group's slug or one of its `aliases` lands in that group, under its name ("cape town" -> Cape Town).
  Existing sign-ups keep what is stored; the page, the list and the door show the group's name.
- **The data is not in this repo** (it is public, and a logo may be unrevealed): `inv/groups.json`
  (token, slug, name, school, contact, logo key, logo version, aliases, named) and `inv/logo/<slug>.png` in
  the bucket. `/logo?g=<token>&v=<version>` sends a logo only to someone with the link. The role can
  read `inv/*` (policy pulebord-data), nothing more.
- `invites.py` here does the rest: `list`, `add NAME --school --contact --alias --logo`, `logo SLUG
  FILE`, `named SLUG on|off` (the name under the logo too), `new-link SLUG` (if a link leaks; the old one stops working), `remove SLUG`, `md FILE`.
  The Lambda sees a change within a minute.
- **/julebord-liste** lists every linked group, signed up or not, with school, contact, the count and
  "Kopier lenke"; "Kopier alle lenker" copies "Name: link" lines for the lot.
- A sign-up through a link has `"link": true` in its file.

## Deregistering (2026-12-12)

Alexander asked for a way to deregister, approved a mockup, and wanted it to work for everyone who
already had a ticket. Under the ticket on /julefest (after the Vipps login, as for "Endre billetten")
there is a quiet "Kan du ikke komme? Meld deg av"; it opens a card to confirm ("Ja, meld meg av" in
red, "Nei, behold billetten"), then "Du er meldt av" with "Få billett igjen".

- `POST /avmelding {pass}` moves `p/<id>.json` to `off/<id>.json` with `"cancelled": <time>` (the copy
  first, then the delete, so the file is never in neither). The count of tickets lists `p/` only, so
  the place is free at once. Asking again answers the same; someone checked in at the door gets 409.
- The person gets an e-mail "du er meldt av" (no PDF). The ticket e-mail now says "Kan du ikke komme?
  Logg inn og meld deg av."; the ones sent before have "Endre billetten", which leads to the same page.
- Logging in again shows "Du er meldt av"; "Få billett igjen" opens the form with the e-mail filled in,
  and signing up moves the file back to `p/` (same ticket number, the old QR works again; the file gets
  `back` and `cancelled_before`). With all tickets taken they get "Du er meldt av, og alle billettene er tatt."
- The door (`/sjekk`) answers `cancelled`: billett.html goes red, MELDT AV, with when.
- /julebord-liste: "N meldt av" in the summary, a "Meldt av" block at the bottom, and a "Meldt av"
  column in the CSV. An `off/` copy beside a live `p/` file (the move back half done) is not listed.

## Born in 2008 only

Asked for on 2026-12-08: only people born in 2008 get a ticket (`BORN_YEAR` in lambda_function.py).
The Lambda asks Vipps for `birthDate` too, which Vipps checks against Folkeregisteret. A login whose
birth date is another year is refused (`403 born`, the page says the party is only for those born in
2008, log line `vipps_login: wrong_year`), and so is a sign-up with such a pass. The date is kept as
`born` in the person's file; the list shows it and the CSV has a Født column, and the door page shows
"Født dd.mm.yyyy · N år" (age in bold under 18: anyone born after 19 Dec 2008 is 17 at the party).

**Vipps only sends the birth date on a Login plan that has it (PLUS or ADVANCED).** The sales unit was
on BASIC until Alexander moved it to PLUS on 2026-12-08 ~21:25. On BASIC, Vipps leaves `birthDate` out without an error, the login goes through
unchecked, `born` is "" and the door page says "Fødselsdato ikke sjekket: be om legitimasjon". The log
line `vipps_login` has `"born": true/false`, which shows whether Vipps sends it. The plan is changed in
portal.vippsmobilepay.com > For developers > the sales unit > Login overview > Your plan; no deploy is
needed after. A later login with the date fills in `born` for someone who signed up unchecked,
even a wrong year (that login is still refused), so the door page shows it, in bold when not 2008.

## Pieces

- `julefest.html`, `julebord-liste.html`, `billett.html` at the repo root: the form, the list and
  the door check. Each has the Lambda's URL in `var API`. `julebord.html` and `pulebord.html`
  forward to `julefest.html`.
- `lambda_function.py` here: the backend, the Lambda **frostline-pulebord** (eu-north-1,
  python3.13, arm64, stdlib and boto3 only), behind the Function URL
  `https://cgjuyrmveyj4kgqodybvo3754y0nutdg.lambda-url.eu-north-1.on.aws`. Its routes are listed at
  the top of the file. CORS is set on the URL config (frostlinenorge.no, www, and the local
  preview at 127.0.0.1:8765 and localhost:8765), not in the code.
- S3 bucket **frostline-pulebord**, private, versioned: one JSON file per person at `p/<id>.json`
  (id: a hash of their Vipps id; the Vipps id itself is not stored), and the old group sign-ups at
  `reg/<slug>.json`. A change overwrites the file, and the version before stays in the bucket.
- IAM role **frostline-pulebord-role** (inline policy `pulebord-data`): read and write `p/*` and
  `reg/*` in that bucket, read, write and delete `off/*`, delete `p/*` (deregistering moves the file), list the bucket, read the two SSM parameters below, CloudWatch logs.
  Listing the whole bucket matters: without it S3 answers 403 instead of 404 for someone who has
  not signed up yet.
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

- `NOTIFY_EACH`: `1` sends a copy of every sign-up and change to `NOTIFY` (comma-separated,
  default post@frostlinenorge.no). Off by default.
- `CLOSES_AT`: an ISO time such as `2027-04-20T23:59:00+02:00`; after it the form says
  "Påmeldingen er stengt" and sign-ups and changes are refused. `CLOSED=1` closes it at once.
- `BUCKET`, `SITE`, `ADMIN_KEY`.
- `VIPPS`: must be `1`: a sign-up is the person's Vipps login. Unset, nobody can sign up.
  `VIPPS_PARAM` (default `/frostline/vipps-login`) and `VIPPS_BASE` (default `https://api.vipps.no`;
  `https://apitest.vipps.no` with test keys) rarely need changing.

Change one without touching the others (the call replaces the whole environment, so read it
first):

    aws lambda get-function-configuration --region eu-north-1 --function-name frostline-pulebord --query Environment

## Vipps login

Asked for on 2026-12-08: everyone logs in with Vipps first, and their name and phone come from
Vipps (verified, and locked on the form); the group and e-mail are typed. The Vipps
login on the Shopify stores is the Shopify app and cannot be borrowed by this page, so the page
uses the Vipps Login API directly with the Frostline sales unit's own keys.

How it runs: the page asks the Lambda for the Vipps address (`GET /vipps/start`, a signed `state`,
15 minutes), Vipps sends the browser back to `https://frostlinenorge.no/julebord?code=...&state=...`,
which forwards to /julefest with the query,
the page posts both to `POST /vipps/login`, and the Lambda checks the state's signature and age,
swaps the code for the person's name, phone and birth date (`openid name phoneNumber birthDate`) and returns a signed pass
(6 hours) with their sign-up if they have one. `POST /meg` gives the same for a pass the tab kept,
and `POST /pamelding` saves the sign-up, taking name and phone from the pass. The page also compares
the state with the copy the tab kept, but goes on when the tab has none: a phone can come back from
the Vipps app in another browser (Safari instead of Instagram's), and the Lambda's own check is the
one that counts. The passes are signed with a key made from `ADMIN_KEY`, so there is no extra secret.

The Vipps keys and the mail password are read from SSM every 10 minutes, and again at once when
Vipps or the mail server turns them down, so after `vipps-keys.sh` (new keys) or a new mailbox
password nothing needs deploying. The logs show `vipps_start`, `vipps_login` and any
`vipps_state_failed`, `vipps_token_failed` or `mail_failed`.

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

`./deploy.sh` here zips `lambda_function.py`, `ticket.py` and `ticket-head.jpg` and ships them
(code only, the environment stays), then calls `/status`. The page changes go live with a normal commit and push of this repo.

## Removing a sign-up

The list page does not show the file names; find a person's file by their name:

    aws s3 sync s3://frostline-pulebord/p/ /tmp/julefest-p && grep -l "Ola Nordmann" /tmp/julefest-p/*.json
    aws s3 rm s3://frostline-pulebord/p/<id>.json
    aws s3 rm s3://frostline-pulebord/reg/<slug>.json      # an old group sign-up
    aws s3 rm s3://frostline-pulebord/off/<id>.json        # someone who deregistered

That leaves a delete marker; the old versions stay until deleted with `delete-object --version-id`.
