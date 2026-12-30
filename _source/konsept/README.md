# Gratis klær på konsept

frostlinenorge.no/konsept (`konsept.html`): a person types their group and its area or school, and presses "Meld på med Vipps". Name and phone come from Vipps. One entry per
Vipps person; entering again ("Endre") changes it. Asked for by Alexander on 2026-12-27.

The title is "Vinn gratis konseptklær" since the same evening, under a large "Giveaway" and with "gratis" in
italics since 2026-12-29 (his too). The line under it is the second prize, also his: 20 groups win 15 000 kr off
their order. It is for groups with their release party in 2027 only:
there is no year to pick, the page sends 2027 and the backend takes nothing else. The greyed-out examples ("Fontana 2026",
"Nesbru") and the area or school (2026-12-29) are his; an entry from before that has no area. The limit, max 5 000 kr
per person, is his too and is in three places in `konsept.html`, change them together: in "Vilkår" and in
the two descriptions at the top (not under the title: he took it off). "Vilkår" says that and, since
2026-12-29, that the 15 000 kr discount needs an order of at least 70 000 kr. Both are his; add no other terms.

**One box** over the button since 2026-12-29 (his), required and never ticked beforehand: the terms, and that Frostline stores the
details. A second box, a yes to offers by SMS and phone, was up for under an hour the same day; he took it off. So nobody has
agreed to offers: use the numbers to reach the winners only (markedsføringsloven § 15).

Frostline sees the entries at /konsept-liste, with search and CSV. No column for the year: everyone is 2027 (his, 2026-12-29). It has had its own key since
2026-12-30 (his), no longer the one for /julebord-liste. A browser keeps it after the first time:

    open "https://frostlinenorge.no/konsept-liste#$(security find-generic-password -s frostline-konsept-admin -a admin -w)"

**Groups that are almost the same name are one group on the list** since 2026-12-30 (his). `teams.py` decides it each time the list
opens; nothing stored is changed. Year, capitals, spaces, signs and a leading "The" do not count, nor does one typo when the
name is long and the place the same. The same name in two regions stays two groups, with the place in the name: "Fontana (Bodø)".
The list shows each group once with how many have signed up, and in grey what a person typed when it differs. The CSV has both,
"Gruppe" and "Skrevet som": count and draw by "Gruppe". Two groups wrongly together because a place is unknown: add the word to
`REGIONS` in `teams.py` and run `deploy.sh`.

## Pieces

- `konsept.html`, `konsept-liste.html` at the repo root, hand-written, noindex, in no menu.
- `julebord.html`: the only redirect URI registered with Vipps. A login whose state starts with `konsept.` is
  passed on to /konsept, any other to /julefest. Keep it.
- `personvern.html#konsept`: what is stored and why. It says the entries are deleted when the giveaway is over.
- `lambda_function.py`: the Lambda **frostline-konsept** (eu-north-1), its own role and the private, versioned
  bucket **frostline-konsept** (`p/<id>.json`). It shares the Vipps keys with the julefest sign-up
  (SSM `/frostline/vipps-login`) and nothing else.
- `teams.py`: which sign-ups are the same group, shipped with the Lambda.
- `deploy.sh`: makes all of that on the first run and writes the Function URL into the two pages, then ships
  code only. The pages go live with a push to main.
- `dev.py`: the whole flow on this Mac with a stand-in for Vipps, nothing saved:
  `python3.14 _source/konsept/dev.py`, then http://127.0.0.1:8766/konsept and /konsept-liste#dev.

## Settings (Lambda environment)

`CLOSES_AT` (ISO time, `2027-01-31T23:59:00+01:00`) or `CLOSED=1` closes the sign-up. The call replaces the
whole environment, so read it first and send `ADMIN_KEY` and `LIST_KEY` back with it. `LIST_KEY` is the key for the list: to change it,
set a new one there and in the Keychain item `frostline-konsept-admin`. `ADMIN_KEY` only signs the Vipps state; changing it breaks
the logins under way. The year is `YEARS` in
`lambda_function.py` and `YEAR` in `konsept.html`; change both.

## When it is over

Close it, pick the winner of the clothes and the 20 groups that get 15 000 kr off, then delete the entries, every version of them (the bucket is versioned).
