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

**Two boxes** over the button since 2026-12-29 (he asked for both; which is required and the texts are mine). The first must be ticked: the terms, and that
Frostline stores the details. The second is optional, never ticked beforehand, and is the consent to offers by SMS and phone
(markedsføringsloven § 15). The winners may be contacted without it. For offers use only the people with "Ja" under "Kan få
tilbud" on the list; the CSV also has the time they said yes. The latest sign-up counts, so entering again with the box empty takes a yes back.
Someone who takes it back in a DM: set `contact` to false in their file. Entries from before the boxes count as "Nei".

Frostline sees the entries at /konsept-liste, with search and CSV. It opens with the same key as
/julebord-liste, so a browser that has opened that one is already in. Otherwise:

    open "https://frostlinenorge.no/konsept-liste#$(security find-generic-password -s frostline-pulebord-admin -a admin -w)"

## Pieces

- `konsept.html`, `konsept-liste.html` at the repo root, hand-written, noindex, in no menu.
- `julebord.html`: the only redirect URI registered with Vipps. A login whose state starts with `konsept.` is
  passed on to /konsept, any other to /julefest. Keep it.
- `personvern.html#konsept`: what is stored and why. It says the entries are deleted when the giveaway is over, except
  name, number and group of those who said yes to offers, which are kept until they say no.
- `lambda_function.py`: the Lambda **frostline-konsept** (eu-north-1), its own role and the private, versioned
  bucket **frostline-konsept** (`p/<id>.json`). It shares the Vipps keys with the julefest sign-up
  (SSM `/frostline/vipps-login`) and nothing else.
- `deploy.sh`: makes all of that on the first run and writes the Function URL into the two pages, then ships
  code only. The pages go live with a push to main.
- `dev.py`: the whole flow on this Mac with a stand-in for Vipps, nothing saved:
  `python3.14 _source/konsept/dev.py`, then http://127.0.0.1:8766/konsept and /konsept-liste#dev.

## Settings (Lambda environment)

`CLOSES_AT` (ISO time, `2027-01-31T23:59:00+01:00`) or `CLOSED=1` closes the sign-up. The call replaces the
whole environment, so read it first and send `ADMIN_KEY` back with it. The year is `YEARS` in
`lambda_function.py` and `YEAR` in `konsept.html`; change both.

## When it is over

Close it, pick the winner of the clothes and the 20 groups that get 15 000 kr off, then delete the entries, every version of them (the bucket is versioned). First save name, number, group and the time of the yes for those with "Ja" to offers: they may be kept.
