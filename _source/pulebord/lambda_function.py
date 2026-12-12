"""Julefest påmelding: the backend behind frostlinenorge.no/julefest (Frostlines julefest, "Årets aller aller siste
happening."; built as "Pulebord" on 2026-12-08 and renamed the same day, which is why the AWS names
below still say pulebord).

One sign-up per person (since the evening of 2026-12-08; before that it was one per russ group).
Each person logs in with Vipps, which gives their name and phone, and types their group and e-mail.
A sign-up is a JSON file in S3: BUCKET, key p/<id>.json, where id is a hash of the person's Vipps id,
so one person has one sign-up and logging in again opens it to change. The bucket is versioned, so a
change never loses what was there before. The group sign-ups from before (reg/<slug>.json: a contact
person and a list of names) stay in the bucket and /liste returns them as "old".

At most MAX_TICKETS people get a ticket (1000, Alexander 2026-12-11). After that only those who have
one can log in, to see or change it.

The group a person types is matched to one already signed up by its slug (case, spaces and æøå do
not count) and saved with that group's spelling, so "bomba" and "Bomba " land in Bomba. Each spelling
is an empty object under NAMES, so a login lists them in one call and never reads every sign-up.

The mail host (domene.no) sends 100 e-mails an hour for the domain, queues the next 100 and drops the
rest, so at most MAIL_PER_HOUR go out right away. A person over that gets the ticket on the page, has
"mailed": "" in the file, and gets the e-mail from send_waiting, which EventBridge runs every 10
minutes (rule frostline-pulebord-mail).

The person gets a confirmation from post@frostlinenorge.no over the mailbox's own SMTP. NOTIFY gets
a copy of each sign-up only when the env NOTIFY_EACH is "1": with one per person that could be
hundreds of e-mails, and the list page has them all.

Runs as the Lambda function "frostline-pulebord" (eu-north-1, python3.13, stdlib + boto3 only)
behind a Function URL. CORS is set on the URL config, not here. See README.md beside this file.

Routes:
  GET  /status        {open, vipps, full}; with ?g=<group link> also {invite}
  GET  /logo          ?g=<group link>: that group's logo, the picture itself
  GET  /vipps/start   {url, state}: where to send the browser to log in with Vipps (?g= rides in the state)
  POST /vipps/login   {code, state} from Vipps' redirect -> {pass, name, phone, me, groups, invite}
  POST /meg           {pass} -> {name, phone, me, groups}; me is this person's sign-up or null
  POST /pamelding     {pass, group, email, g?} -> saves this person's sign-up, new or changed
  POST /avmelding     {pass} -> deregisters this person: the ticket stops working (since 2026-12-12)
  GET  /liste         everything; header Authorization: Bearer <ADMIN_KEY>
  POST /sjekk         {t} from a ticket's QR code -> checks the person in; same header as /liste

Since the evening of 2026-12-08 a sign-up is a free ticket that people need to get in (Alexander):
the e-mail carries a PDF ticket and its QR code, and the page shows the QR code too (ticket.py
beside this file draws both). The code holds SITE/billett#<token>, token = the person id and a
signature; at the door a phone camera opens that page, which checks the person in with /sjekk.

Deregistering (Alexander, 2026-12-12): someone logged in with Vipps can give the ticket back on the page.
The sign-up moves from p/<id>.json to OFF (off/<id>.json, with "cancelled": when), so the count of
tickets, which lists p/, frees the place at once. The door then says "cancelled" for that ticket, the
list shows the person under "Meldt av", and signing up again moves the file back (a ticket again, if
there are places left). Someone already checked in at the door cannot deregister.

Each group has its own link (Alexander, 2026-12-12): SITE/julefest?g=<random token>. The page then shows
that group's logo (or its name, with no logo) and the group is set, not typed. The groups, their tokens
and logos are INVITES and inv/logo/ in the bucket, never in the repo (the repo is public, and a logo
may not be revealed yet): /logo sends a logo only to someone with its link. invites.py beside this file
adds groups, logos and new links, and lists the links. A group's slug (and any "aliases", other slugs
people have typed for it) makes sign-ups typed on the plain page land in the same group, in its name.

Vipps login: the keys are the SSM SecureString VIPPS_PARAM, JSON {client_id, client_secret,
subscription_key, msn}, from the sales unit in portal.vippsmobilepay.com; Vipps redirects back to
SITE/julebord, which must be registered there exactly (that page only forwards to /julefest with
the query, so the Vipps settings did not change when the page moved). The keys are read again every 10 minutes, and
at once when Vipps turns them down, so new keys stored with vipps-keys.sh work without a deploy.
A pass is a token this Lambda signs (with a key made from ADMIN_KEY) holding the Vipps id, name and
phone; the page keeps it for the tab and sends it with every call.
"""
import base64
import collections
import concurrent.futures
import datetime as dt
import hashlib
import hmac
import html
import json
import os
import re
import secrets
import smtplib
import ssl
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from email.message import EmailMessage
from email.utils import formataddr, formatdate, make_msgid

import boto3
from botocore.exceptions import ClientError

import ticket

BUCKET = os.environ.get("BUCKET", "frostline-pulebord")
PEOPLE = "p/"      # one file per person
OFF = "off/"       # the same, for people who have deregistered ("meldt av"); not counted as tickets
OLD = "reg/"       # the group sign-ups from before 2026-12-08 evening
NAMES = "reg/names/"   # an empty object per group spelling: <slug>/<the spelling in base64url>
INVITES = "inv/groups.json"   # the groups' own links (token -> group, logo); written by invites.py
INVITE_RE = re.compile(r"^[a-z0-9]{8,32}$")
MAX_TICKETS = int(os.environ.get("MAX_TICKETS", "1000"))
MAIL_PER_HOUR = int(os.environ.get("MAIL_PER_HOUR", "90"))
ADMIN_KEY = os.environ.get("ADMIN_KEY", "")
SITE = os.environ.get("SITE", "https://frostlinenorge.no")
NOTIFY = [a.strip() for a in os.environ.get("NOTIFY", "post@frostlinenorge.no").split(",") if a.strip()]
NOTIFY_EACH = os.environ.get("NOTIFY_EACH", "") == "1"
CLOSES_AT = os.environ.get("CLOSES_AT", "")  # ISO 8601, e.g. 2026-12-19T12:00:00+01:00
CLOSED = os.environ.get("CLOSED", "") == "1"
EVENT = "Frostlines julefest"
TAGLINE = '"Årets aller aller siste happening."'
WHEN = "Brambanis vei 2, 19. desember kl. 22:00"   # place (1337 Sandvika; was "Sandvika" until 12-08), date and start, in the e-mail and on the ticket
DRESS = "Dresscode: russegenser"          # and under that
PAGE = f"{SITE}/julefest"                 # the page, and the address people share
TICKET_URL = f"{SITE}/billett#"           # + token: what a ticket's QR code holds
TICKET_LABEL = "BILLETT"   # over the QR code in the e-mail and on the PDF ("GRATISBILLETT" until 2026-12-09)
NEED = "Du trenger billetten for å komme inn."   # Alexander's words, on the page, the e-mail and the ticket
TICKET_FILE = "Frostlines-julefest-billett.pdf"

SMTP_HOST = "mail.frostlinenorge.no"
SMTP_PORT = 465
SMTP_USER = "post@frostlinenorge.no"
SMTP_PARAM = os.environ.get("SMTP_PARAM", "/frostline/post-smtp-password")
FROM_NAME = "Frostline"
LOGO_URL = "https://frostlinenorge.no/cdn/shop/t/2/assets/frostline-logo-navy-email.png"

VIPPS = os.environ.get("VIPPS", "") == "1"
VIPPS_PARAM = os.environ.get("VIPPS_PARAM", "/frostline/vipps-login")
VIPPS_BASE = os.environ.get("VIPPS_BASE", "https://api.vipps.no")  # https://apitest.vipps.no with test keys
VIPPS_REDIRECT = f"{SITE}/julebord"   # registered in the Vipps portal; forwards to /julefest
VIPPS_SCOPE = "openid name phoneNumber birthDate"
# Only people born this year get a ticket. Vipps sends the birth date (checked against Folkeregisteret)
# only on a Login plan that has it (PLUS or ADVANCED); on BASIC it leaves it out without an error, and
# the login goes through unchecked, marked so in the person's record and at the door.
BORN_YEAR = "2008"
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
PASS_HOURS = 6     # how long a Vipps login lasts on the page before it asks again
KEYS_TTL = 600     # seconds before the Vipps keys and the mail password are read from SSM again
GROUPS_TTL = 60    # seconds the list of group names is kept between reads of the bucket
COUNT_TTL = 10     # seconds the number of tickets is kept, where it need not be exact

MAX_BODY = 16 * 1024
EMAIL_RE = re.compile(r"^[^@\s,;<>]+@[^@\s,;<>]+\.[A-Za-z]{2,}$")
# endings people mistype, none of them real: more than 5 undeliverable e-mails in an hour and the mail
# host blocks the mailbox for an hour
TYPO_RE = re.compile(r"\.(con|cim|cpm|vom|xom|comm|coom|nno|noo)$")

s3 = boto3.client("s3")
ssm = boto3.client("ssm")
_secrets = {}           # SSM name -> (value, read at)
_groups = (0.0, {})     # (read at, {slug: spelling})
_count = (0.0, 0, 0)    # (read at, tickets, how many of them were saved in the last hour)
_invites = (0.0, {}, {})   # (read at, {token: group}, {slug or alias: group})
_logos = {}             # S3 key -> (version, bytes, content type)


# ---------- helpers ----------

def reply(code, data):
    return {
        "statusCode": code,
        "headers": {"content-type": "application/json; charset=utf-8", "cache-control": "no-store"},
        "body": json.dumps(data, ensure_ascii=False),
    }


def now():
    return dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat()


def is_open():
    if CLOSED:
        return False
    if CLOSES_AT:
        try:
            return dt.datetime.now(dt.timezone.utc) < dt.datetime.fromisoformat(CLOSES_AT)
        except ValueError:
            pass
    return True


def clean(s, limit):
    s = unicodedata.normalize("NFC", str(s or ""))
    s = re.sub(r"[\x00-\x1f\x7f]", " ", s)
    return re.sub(r"\s+", " ", s).strip()[:limit]


FOLD = str.maketrans({"æ": "ae", "ø": "o", "å": "a", "ä": "a", "ö": "o", "ü": "u", "ß": "ss"})


def slugify(name):
    s = name.lower().translate(FOLD)
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", s).strip("-")[:60]


def body_json(event):
    raw = event.get("body") or ""
    if event.get("isBase64Encoded"):
        raw = base64.b64decode(raw).decode("utf-8", "replace")
    if len(raw) > MAX_BODY:
        raise ValueError("too_big")
    try:
        data = json.loads(raw or "{}")
    except json.JSONDecodeError:
        raise ValueError("bad_json")
    if not isinstance(data, dict):
        raise ValueError("bad_json")
    return data


def secret(name, fresh=False):
    """A SecureString from SSM, kept for KEYS_TTL seconds; fresh=True reads it again now."""
    value, at = _secrets.get(name, (None, 0.0))
    if fresh or value is None or time.time() - at > KEYS_TTL:
        value = ssm.get_parameter(Name=name, WithDecryption=True)["Parameter"]["Value"]
        _secrets[name] = (value, time.time())
    return value


# ---------- storage ----------

def person_id(sub):
    return hashlib.sha256(f"julefest:{sub}".encode()).hexdigest()[:32]


def person_key(pid):
    return f"{PEOPLE}{pid}.json"


def off_key(pid):
    return f"{OFF}{pid}.json"


def load(key):
    try:
        obj = s3.get_object(Bucket=BUCKET, Key=key)
    except ClientError as e:
        if e.response["Error"]["Code"] in ("NoSuchKey", "404"):
            return None
        raise
    return json.loads(obj["Body"].read())


def save_person(rec, key=None):
    s3.put_object(Bucket=BUCKET, Key=key or person_key(rec["id"]), ContentType="application/json; charset=utf-8",
                  Body=json.dumps(rec, ensure_ascii=False, indent=1).encode())


def listing(prefix):
    for page in s3.get_paginator("list_objects_v2").paginate(Bucket=BUCKET, Prefix=prefix):
        yield from page.get("Contents", [])


def ticket_count(fresh=False):
    """(tickets given out, how many of them were saved in the last hour: about the e-mails sent in it)"""
    global _count
    if fresh or time.time() - _count[0] > COUNT_TTL:
        hour_ago = dt.datetime.now(dt.timezone.utc) - dt.timedelta(hours=1)
        saved = [o["LastModified"] for o in listing(PEOPLE) if o["Key"].endswith(".json")]
        _count = (time.time(), len(saved), sum(t > hour_ago for t in saved))
    return _count[1:]


def is_full(fresh=False):
    return ticket_count(fresh)[0] >= MAX_TICKETS


def load_all(prefix):
    keys = [o["Key"] for o in listing(prefix) if o["Key"].endswith(".json")]
    with concurrent.futures.ThreadPoolExecutor(max_workers=16) as pool:
        recs = [r for r in pool.map(load, keys) if r]
    return sorted(recs, key=lambda r: r.get("created", ""))


def best(counter):
    """The spelling to show for a group: one with capitals before an all-lowercase one, then the
    one most people used."""
    return max(counter.items(), key=lambda kv: (not kv[0].islower(), kv[1]))[0]


def group_names(fresh=False):
    """{slug: best(spellings)} of every group anyone has signed up with."""
    global _groups
    at, names = _groups
    if fresh or time.time() - at > GROUPS_TTL:
        spellings = collections.defaultdict(collections.Counter)
        for o in listing(NAMES):
            try:
                slug, spelling = o["Key"][len(NAMES):].split("/")
                spellings[slug][unb64(spelling).decode()] += 1
            except ValueError:
                continue
        names = {slug: best(c) for slug, c in spellings.items()}
        _groups = (time.time(), names)
    return names


def add_group(slug, spelling):
    if group_names().get(slug) != spelling:
        s3.put_object(Bucket=BUCKET, Key=f"{NAMES}{slug}/{b64(spelling.encode())}", Body=b"",
                      ContentType="text/plain")
        group_names()[slug] = spelling


def group_list():
    return sorted({canonical(s, n)[1] for s, n in group_names().items()}, key=lambda g: g.lower())


# ---------- the groups' own links ----------

def invites(fresh=False):
    """({token: group}, {slug or alias: group}) from INVITES, kept GROUPS_TTL seconds. A group is
    {token, slug, name, school, contact, logo (S3 key or ""), logo_v, aliases, named}."""
    global _invites
    if fresh or time.time() - _invites[0] > GROUPS_TTL:
        try:
            groups = (load(INVITES) or {}).get("groups", [])
        except Exception as e:  # noqa: BLE001  a bad file must not stop the sign-up: keep the last good one
            print(json.dumps({"invites_failed": type(e).__name__, "detail": str(e)[:200]}))
            _invites = (time.time(), _invites[1], _invites[2])
            return _invites[1:]
        by_token = {g["token"]: g for g in groups}
        by_slug = {s: g for g in groups for s in [g["slug"]] + g.get("aliases", [])}
        _invites = (time.time(), by_token, by_slug)
    return _invites[1:]


def invite(token):
    """The group whose link holds this token, or None."""
    token = str(token or "").strip().lower()
    return invites()[0].get(token) if INVITE_RE.match(token) else None


def public(inv):
    """What a page with the group's link may know of it. A group with a logo shows only the logo
    (Alexander, 2026-12-12), unless "named": its name under the logo too, for a logo with no name in it."""
    if not inv:
        return None
    return {"g": inv["token"], "name": inv["name"], "logo": inv.get("logo_v", "") if inv.get("logo") else "",
            "named": bool(inv.get("named"))}


def canonical(slug, name):
    """(slug, name) of a group: an invited group's own, so "Cape town" typed on the plain page is Cape Town."""
    inv = invites()[1].get(slug)
    return (inv["slug"], inv["name"]) if inv else (slug, name)


def group_of(rec):
    return canonical(rec.get("group_slug") or slugify(rec["group"]), rec["group"])


def query(event):
    return event.get("queryStringParameters") or {}


def logo(event):
    inv = invite(query(event).get("g"))
    if not inv or not inv.get("logo"):
        return reply(404, {"error": "no_logo"})
    key, v = inv["logo"], inv.get("logo_v", "")
    if _logos.get(key, ("",))[0] != v:
        obj = s3.get_object(Bucket=BUCKET, Key=key)
        _logos[key] = (v, obj["Body"].read(), obj.get("ContentType") or "image/png")
    _, raw, kind = _logos[key]
    # the page asks for it with ?v=<logo_v>, so a new logo is a new address and this one can be kept long
    return {"statusCode": 200, "isBase64Encoded": True, "body": base64.b64encode(raw).decode(),
            "headers": {"content-type": kind, "cache-control": "public, max-age=604800, immutable"}}


def mine(rec):
    """What the page gets back of a person's own sign-up, with the ticket's number and QR code."""
    if not rec:
        return None
    m = ticket.qr(ticket_code(rec["id"]))
    return dict({k: rec[k] for k in ("name", "phone", "email", "created", "updated")}, group=group_of(rec)[1],
                ticket=ticket_no(rec["id"]), qr={"n": len(m), "d": ticket.svg_path(m)},
                inside=bool(rec.get("checked_in")))


def gone(rec):
    """What the page gets back of a person who has deregistered: enough to say so and to sign up again."""
    if not rec:
        return None
    return {"name": rec["name"], "email": rec["email"], "group": group_of(rec)[1],
            "ticket": ticket_no(rec["id"]), "cancelled": rec.get("cancelled", "")}


# ---------- tickets ----------

def ticket_key():
    # made from ADMIN_KEY like the passes, so a new ADMIN_KEY makes every ticket sent so far invalid
    return hmac.new(ADMIN_KEY.encode(), b"julefest-ticket", hashlib.sha256).digest()


def ticket_token(pid):
    raw = bytes.fromhex(pid)
    return b64(raw) + "." + b64(hmac.new(ticket_key(), raw, hashlib.sha256).digest()[:6])


def ticket_code(pid):
    return TICKET_URL + ticket_token(pid)


def ticket_pid(token):
    """The person id in a ticket token, if its signature holds."""
    try:
        body, sig = str(token or "").strip().split(".")
        raw = unb64(body)
    except (ValueError, TypeError):
        return None
    if len(raw) != 16:
        return None
    good = b64(hmac.new(ticket_key(), raw, hashlib.sha256).digest()[:6])
    return raw.hex() if hmac.compare_digest(sig, good) else None


def ticket_no(pid):
    """The number printed on the ticket, for finding someone on the list when the code will not scan."""
    s = base64.b32encode(bytes.fromhex(pid)).decode()[:8]
    return f"{s[:4]}-{s[4:]}"


# ---------- e-mail ----------

def confirmation(rec, updated):
    first = rec["name"].split(" ")[0]
    group = rec["group"]
    # Since 2026-12-08 evening the sign-up is a free ticket, and you need it to get in (Alexander). Since
    # 2026-12-09 the words say "billett", never "gratisbillett" (Alexander).
    if updated:
        subject = f"{EVENT}: billetten din er endret"
        lead = "Billetten din er endret. Du har billett."
    else:
        subject = f"{EVENT}: billetten din"
        lead = "Du har billett."
    need = NEED
    number = ticket_no(rec["id"])
    rows = [("Navn", rec["name"]), ("Telefon", rec["phone"]), ("E-post", rec["email"]), ("Gruppe", group)]
    plain = (
        f"{EVENT}\n{WHEN}\n{DRESS}\n\nHei {first},\n\n{lead}\n{need}\n"
        f"Billetten med QR-koden ligger vedlagt ({TICKET_FILE}).\n\n"
        + "".join(f"{k}: {v}\n" for k, v in rows + [("Billettnr.", number)])
        + f"\nEndre billetten: logg inn med Vipps på {PAGE}\n"
        + f"Kan du ikke komme? Logg inn og meld deg av.\n\nFrostline\nfrostlinenorge.no\n"
    )
    e = html.escape
    table = "".join(
        f'<tr><td style="padding:3px 14px 3px 0;color:#8e8e97;vertical-align:top">{e(k)}</td>'
        f'<td style="padding:3px 0;font-weight:bold">{e(v)}</td></tr>'
        for k, v in rows
    )
    rich = f"""<!DOCTYPE html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width"></head>
<body style="margin:0;padding:0;background:#f4f4f5">
<div style="max-width:560px;margin:0 auto;padding:28px 20px;font-family:Arial,Helvetica,sans-serif;font-size:15px;line-height:1.5;color:#09090b">
<img src="{LOGO_URL}" alt="FROSTLINE" width="220" height="30" style="display:block;width:220px;height:30px;border:0;margin:0 0 28px 0">
<div style="background:#fff;border-radius:14px;padding:26px 24px">
<p style="margin:0 0 4px 0;font-size:11px;letter-spacing:.16em;text-transform:uppercase;color:#8e8e97">{e(TAGLINE)}</p>
<p style="margin:0 0 2px 0;font-size:22px;font-weight:bold">{e(EVENT)}</p>
<p style="margin:0;font-size:15px;font-weight:bold;color:#52525b">{e(WHEN)}</p>
<p style="margin:0 0 20px 0;font-size:14px;color:#71717a">{e(DRESS)}</p>
<p style="margin:0 0 14px 0">Hei {e(first)},</p>
<p style="margin:0 0 4px 0;font-weight:bold">{e(lead)}</p>
<p style="margin:0 0 18px 0">{e(need)}</p>
<div style="margin:0 0 20px 0;padding:18px 0;text-align:center;border-top:1px dashed #d4d4d8;border-bottom:1px dashed #d4d4d8">
<p style="margin:0 0 10px 0;font-size:11px;letter-spacing:.22em;font-weight:bold;color:#52525b">{e(TICKET_LABEL)}</p>
<img src="cid:{QR_CID}" width="200" height="200" alt="QR-kode for billetten" style="display:block;width:200px;height:200px;margin:0 auto;border:0">
<p style="margin:10px 0 0 0;font-size:13px;letter-spacing:.12em;font-weight:bold;color:#71717a">{e(number)}</p>
</div>
<table role="presentation" cellpadding="0" cellspacing="0" style="border-collapse:collapse;margin:0 0 22px 0;font-size:15px">{table}</table>
<a href="{e(PAGE)}" style="display:inline-block;padding:12px 22px;border-radius:999px;background:#09090b;color:#fff;font-weight:bold;text-decoration:none">Endre billetten</a>
<p style="margin:12px 0 0 0;font-size:13px;color:#8e8e97">Logg inn med Vipps igjen for å endre.<br>Kan du ikke komme? Logg inn og meld deg av.</p>
</div>
<p style="margin:18px 0 0 0;font-size:13px;color:#8e8e97">Frostline · <a href="{SITE}" style="color:#8e8e97">frostlinenorge.no</a></p>
</div></body></html>"""
    code = ticket_code(rec["id"])
    files = {
        "qr": ticket.png(ticket.qr(code), scale=10),
        "pdf": ticket.pdf(code=code, name=rec["name"], group=group, phone=rec["phone"],
                          number=f"BILLETTNR. {number}", event=EVENT, tagline=TAGLINE, when=WHEN,
                          dress=DRESS, label=TICKET_LABEL, need=NEED),
    }
    return subject, plain, rich, files


def farewell(rec):
    """The e-mail that says the person is deregistered and the ticket no longer works."""
    first = rec["name"].split(" ")[0]
    number = ticket_no(rec["id"])
    subject = f"{EVENT}: du er meldt av"
    lead = "Du er meldt av."
    gone_ = "Billetten gjelder ikke lenger."
    rows = [("Navn", rec["name"]), ("Gruppe", group_of(rec)[1]), ("Billettnr.", number)]
    plain = (
        f"{EVENT}\n{WHEN}\n\nHei {first},\n\n{lead}\n{gone_}\n\n"
        + "".join(f"{k}: {v}\n" for k, v in rows)
        + f"\nFå billett igjen: logg inn med Vipps på {PAGE}\n\nFrostline\nfrostlinenorge.no\n"
    )
    e = html.escape
    table = "".join(
        f'<tr><td style="padding:3px 14px 3px 0;color:#8e8e97;vertical-align:top">{e(k)}</td>'
        f'<td style="padding:3px 0;font-weight:bold">{e(v)}</td></tr>'
        for k, v in rows
    )
    rich = f"""<!DOCTYPE html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width"></head>
<body style="margin:0;padding:0;background:#f4f4f5">
<div style="max-width:560px;margin:0 auto;padding:28px 20px;font-family:Arial,Helvetica,sans-serif;font-size:15px;line-height:1.5;color:#09090b">
<img src="{LOGO_URL}" alt="FROSTLINE" width="220" height="30" style="display:block;width:220px;height:30px;border:0;margin:0 0 28px 0">
<div style="background:#fff;border-radius:14px;padding:26px 24px">
<p style="margin:0 0 2px 0;font-size:22px;font-weight:bold">{e(EVENT)}</p>
<p style="margin:0 0 20px 0;font-size:15px;font-weight:bold;color:#52525b">{e(WHEN)}</p>
<p style="margin:0 0 14px 0">Hei {e(first)},</p>
<p style="margin:0 0 4px 0;font-weight:bold">{e(lead)}</p>
<p style="margin:0 0 18px 0">{e(gone_)}</p>
<table role="presentation" cellpadding="0" cellspacing="0" style="border-collapse:collapse;margin:0 0 22px 0;font-size:15px">{table}</table>
<a href="{e(PAGE)}" style="display:inline-block;padding:12px 22px;border-radius:999px;background:#09090b;color:#fff;font-weight:bold;text-decoration:none">Få billett igjen</a>
<p style="margin:12px 0 0 0;font-size:13px;color:#8e8e97">Logg inn med Vipps igjen.</p>
</div>
<p style="margin:18px 0 0 0;font-size:13px;color:#8e8e97">Frostline · <a href="{SITE}" style="color:#8e8e97">frostlinenorge.no</a></p>
</div></body></html>"""
    return subject, plain, rich


def notice(rec, updated):
    head = "Endret" if updated else "Ny påmelding"
    subject = f"Julefest, {head.lower()}: {rec['name']} ({rec['group']})"
    plain = (f"{head}: {rec['name']}, {rec['group']}\nTelefon: {rec['phone']}\nE-post: {rec['email']}\n\n"
             f"Hele listen: {SITE}/julebord-liste\n")
    return subject, plain


QR_CID = "billett-qr@frostlinenorge.no"


def message(to, subject, plain, rich=None, reply_to=None, files=None):
    m = EmailMessage()
    m["From"] = formataddr((FROM_NAME, SMTP_USER))
    m["To"] = to
    if reply_to:
        m["Reply-To"] = reply_to
    m["Subject"] = subject
    m["Date"] = formatdate(localtime=True)
    m["Message-ID"] = make_msgid(domain="frostlinenorge.no")
    m.set_content(plain)
    if rich:
        m.add_alternative(rich, subtype="html")
    if files:
        # the QR code shown in the HTML (cid:), and the PDF ticket as an attachment
        m.get_payload()[1].add_related(files["qr"], maintype="image", subtype="png",
                                       cid=f"<{QR_CID}>", filename="billett-qr.png")
        m.add_attachment(files["pdf"], maintype="application", subtype="pdf", filename=TICKET_FILE)
    return m


def smtp_send(msgs):
    """Sends msgs in one connection; returns what the server refused of the first. If the mailbox
    password was changed, reads it again from SSM and tries once more."""
    for attempt in (0, 1):
        try:
            with smtplib.SMTP_SSL(SMTP_HOST, SMTP_PORT, context=ssl.create_default_context(), timeout=12) as s:
                s.login(SMTP_USER, secret(SMTP_PARAM, fresh=attempt == 1))
                refused = s.send_message(msgs[0])
                for m in msgs[1:]:
                    try:
                        s.send_message(m)
                    except smtplib.SMTPException as e:
                        print(json.dumps({"notify_failed": str(e)[:300]}))
                return refused
        except smtplib.SMTPAuthenticationError:
            if attempt:
                raise


BUSY_RE = re.compile(r"limit|exceed|too many|rate|block|try again", re.I)


def send_mail(rec, updated, bye=False):
    """Sends the confirmation (with bye, the one for deregistering) and says what became of it: "sent";
    "refused", the server will not have the address; or "later", the server is down or has had enough
    for now. Never raises: the sign-up is saved either way."""
    try:
        if bye:
            subject, plain, rich = farewell(rec)
            files = None
        else:
            subject, plain, rich, files = confirmation(rec, updated)
        msgs = [message(rec["email"], subject, plain, rich, files=files)]
        if NOTIFY_EACH and not bye:
            nsub, nplain = notice(rec, updated)
            msgs += [message(a, nsub, nplain, reply_to=rec["email"]) for a in NOTIFY]
        smtp_send(msgs)
        print(json.dumps({"mail": "sent"}))
        return "sent"
    except smtplib.SMTPRecipientsRefused as e:
        code, why = next(iter(e.recipients.values()))
        why = why.decode("utf-8", "replace") if isinstance(why, bytes) else str(why)
        print(json.dumps({"mail_refused": code, "detail": why[:300]}))
        return "later" if code < 500 or BUSY_RE.search(why) else "refused"
    except Exception as e:  # noqa: BLE001
        print(json.dumps({"mail_failed": type(e).__name__, "detail": str(e)[:300]}))
        return "later"


def mailed(rec, result):
    """Notes in the person's file what became of the e-mail: when it was sent, "refused", or "" while
    it waits (a file from before 2026-12-11 has no note; its e-mail was sent)."""
    rec["mailed"] = {"sent": now(), "refused": "refused"}.get(result, "")


def send_waiting(context):
    """Sends the e-mails that wait, oldest first, as many as the hour and this run have room for."""
    room = MAIL_PER_HOUR - ticket_count(fresh=True)[1]
    too_new = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(minutes=2)).isoformat()   # may be on its way now
    waiting = [r for r in load_all(PEOPLE) if r.get("mailed") == "" and r["updated"] < too_new]
    waiting.sort(key=lambda r: (r.get("mail_tries", 0), r["created"]))
    sent = failed = 0
    for r in waiting:
        if sent >= room or failed >= 3 or (context and context.get_remaining_time_in_millis() < 20000):
            break
        result = send_mail(r, updated=False)
        rec = load(person_key(r["id"]))   # it may have changed while the others were sent
        if rec and rec["updated"] == r["updated"]:
            mailed(rec, result)
            if result == "later":
                rec["mail_tries"] = rec.get("mail_tries", 0) + 1   # the others go first next time
            save_person(rec)
        sent += result != "later"
        failed += result == "later"
    print(json.dumps({"mail_waiting": len(waiting), "sent_now": sent}))
    return {"waiting": len(waiting), "sent": sent}


# ---------- Vipps login ----------

def vipps_on():
    return VIPPS and bool(ADMIN_KEY)


def vipps_conf(fresh=False):
    return json.loads(secret(VIPPS_PARAM, fresh))


def b64(raw):
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def unb64(s):
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def pass_key():
    # its own key, made from ADMIN_KEY so there is no second secret to keep
    return hmac.new(ADMIN_KEY.encode(), b"julebord-vipps-pass", hashlib.sha256).digest()


def sign(obj):
    body = b64(json.dumps(obj, separators=(",", ":"), ensure_ascii=False).encode())
    return body + "." + b64(hmac.new(pass_key(), body.encode(), hashlib.sha256).digest())


def unsign(s, kind):
    """The object signed by sign(), if the signature holds, it is of this kind and not expired."""
    try:
        body, sig = str(s or "").split(".")
        good = b64(hmac.new(pass_key(), body.encode(), hashlib.sha256).digest())
        if not hmac.compare_digest(sig, good):
            return None
        obj = json.loads(unb64(body))
    except (ValueError, TypeError):
        return None
    if obj.get("k") != kind or obj.get("exp", 0) < int(dt.datetime.now(dt.timezone.utc).timestamp()):
        return None
    return obj


def in_seconds(s):
    return int(dt.datetime.now(dt.timezone.utc).timestamp()) + s


def vipps_http(method, url, headers, data=None):
    """One call to Vipps; returns (status, parsed JSON or {})."""
    req = urllib.request.Request(url, data=data, method=method, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status, json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        try:
            return e.code, json.loads(e.read() or b"{}")
        except ValueError:
            return e.code, {}


def vipps_headers(c):
    h = {"Vipps-System-Name": "frostline", "Vipps-System-Version": "1.0",
         "Vipps-System-Plugin-Name": "julebord", "Vipps-System-Plugin-Version": "1.0"}
    if c.get("msn"):
        h["Merchant-Serial-Number"] = str(c["msn"])
    return h


def tidy_phone(raw):
    d = re.sub(r"\D", "", str(raw or ""))
    if len(d) == 10 and d.startswith("47"):
        return f"+47 {d[2:5]} {d[5:7]} {d[7:]}"
    return "+" + d if d else ""


def vipps_token(code, c):
    basic = base64.b64encode(f"{c['client_id']}:{c['client_secret']}".encode()).decode()
    form = urllib.parse.urlencode({"grant_type": "authorization_code", "code": code,
                                   "redirect_uri": VIPPS_REDIRECT}).encode()
    return vipps_http("POST", f"{VIPPS_BASE}/access-management-1.0/access/oauth2/token",
                      dict(vipps_headers(c), **{"Authorization": f"Basic {basic}",
                           "Content-Type": "application/x-www-form-urlencoded"}), form)


def vipps_start(event):
    if not vipps_on():
        return reply(404, {"error": "vipps_off"})
    c = vipps_conf()
    inv = invite(query(event).get("g"))   # a group's link: the page gets it back after the login
    state = sign(dict({"k": "state", "n": secrets.token_urlsafe(9), "exp": in_seconds(900)},
                      **({"g": inv["token"]} if inv else {})))
    q = urllib.parse.urlencode({"client_id": c["client_id"], "response_type": "code", "scope": VIPPS_SCOPE,
                                "state": state, "redirect_uri": VIPPS_REDIRECT})
    print(json.dumps({"vipps_start": 1}))
    return reply(200, {"ok": True, "state": state,
                       "url": f"{VIPPS_BASE}/access-management-1.0/access/oauth2/auth?{q}"})


def vipps_login(event):
    if not vipps_on():
        return reply(404, {"error": "vipps_off"})
    data = body_json(event)
    code = clean(data.get("code"), 2000)
    state = unsign(data.get("state"), "state")
    if not code or not state:
        print(json.dumps({"vipps_state_failed": 1}))
        return reply(400, {"error": "vipps_state"})
    c = vipps_conf()
    st, tok = vipps_token(code, c)
    if st in (400, 401) and tok.get("error") in ("invalid_client", "unauthorized_client", None):
        fresh = vipps_conf(fresh=True)   # the keys may have been changed with vipps-keys.sh
        if fresh != c:
            c = fresh
            st, tok = vipps_token(code, c)
    if st != 200 or not tok.get("access_token"):
        print(json.dumps({"vipps_token_failed": st, "error": tok.get("error"), "detail": str(tok.get("error_description", ""))[:200]}))
        return reply(502, {"error": "vipps"})
    h = dict(vipps_headers(c), **{"Authorization": f"Bearer {tok['access_token']}"})
    if c.get("subscription_key"):
        h["Ocp-Apim-Subscription-Key"] = c["subscription_key"]
    st, info = vipps_http("GET", f"{VIPPS_BASE}/vipps-userinfo-api/userinfo", h)
    name = clean(info.get("name") or f"{info.get('given_name', '')} {info.get('family_name', '')}", 80)
    phone = tidy_phone(info.get("phone_number"))
    if st != 200 or not info.get("sub") or len(name) < 2 or not phone:
        print(json.dumps({"vipps_userinfo_failed": st, "has": sorted(info)[:12]}))
        return reply(502, {"error": "vipps"})
    born = str(info.get("birthdate") or "")
    born = born if DATE_RE.match(born) else ""
    me = load(person_key(person_id(info["sub"])))
    off = None if me else load(off_key(person_id(info["sub"])))
    if me and born and not me.get("born"):
        me["born"] = born   # signed up before Vipps gave the date: the door sees it from now on
        save_person(me)
    if born and not born.startswith(BORN_YEAR + "-"):
        print(json.dumps({"vipps_login": "wrong_year", "known": bool(me)}))
        return reply(403, {"error": "born", "year": BORN_YEAR})
    p = sign({"k": "pass", "sub": info["sub"], "name": name, "phone": phone, "born": born,
              "exp": in_seconds(PASS_HOURS * 3600)})
    print(json.dumps({"vipps_login": "ok", "known": bool(me), "born": bool(born)}))
    return reply(200, {"ok": True, "pass": p, "name": name, "phone": phone, "me": mine(me), "off": gone(off),
                       "groups": group_list(), "full": not me and is_full(), "invite": public(invite(state.get("g")))})


# ---------- routes ----------

def who_is(data):
    return unsign(data.get("pass"), "pass") if vipps_on() else None


def meg(event):
    who = who_is(body_json(event))
    if not who:
        return reply(401, {"error": "vipps_required"})
    pid = person_id(who["sub"])
    me = load(person_key(pid))
    off = None if me else load(off_key(pid))
    return reply(200, {"ok": True, "name": who["name"], "phone": who["phone"], "me": mine(me), "off": gone(off),
                       "groups": group_list(), "open": is_open(), "full": not me and is_full()})


def sign_up(event):
    if not is_open():
        return reply(403, {"error": "closed"})
    data = body_json(event)
    if clean(data.get("website"), 200):  # the honeypot field people never see
        return reply(200, {"ok": True, "created": True, "email_sent": True, "me": None})
    who = who_is(data)
    if not who:
        return reply(401, {"error": "vipps_required"})
    born = who.get("born") or ""
    if born and not born.startswith(BORN_YEAR + "-"):
        return reply(403, {"error": "born", "year": BORN_YEAR})
    inv = invite(data.get("g"))   # came by the group's own link: the group is that one, whatever was typed
    group = inv["name"] if inv else clean(data.get("group"), 60)
    email = clean(data.get("email"), 120).lower()
    errors = {}
    if len(group) < 2 or not slugify(group):
        errors["group"] = "required"
    if not EMAIL_RE.match(email) or TYPO_RE.search(email):
        errors["email"] = "invalid"
    if errors:
        return reply(400, {"error": "invalid", "fields": errors})
    slug = inv["slug"] if inv else slugify(group)
    if not inv and invites()[1].get(slug):
        slug, group = canonical(slug, group)   # typed the name of a group that has a link
    elif not inv:
        if group.islower():
            group = group[0].upper() + group[1:]   # "bomba" -> "Bomba"
        known = group_names().get(slug)
        if known and not (known.islower() and not group.islower()):
            group = known                          # the spelling the group already has
    pid = person_id(who["sub"])
    old = load(person_key(pid))
    off = None if old else load(off_key(pid))   # deregistered before: a ticket again, if there is room
    tickets, last_hour = ticket_count(fresh=True)
    if not old and tickets >= MAX_TICKETS:
        print(json.dumps({"full": tickets}))
        return reply(403, {"error": "full"})
    stamp = now()
    rec = {
        "event": EVENT,
        "id": pid,
        "group": group,
        "group_slug": slug,
        "name": who["name"],      # name and phone are the ones Vipps verified
        "phone": who["phone"],
        "born": born or (old or off or {}).get("born", ""),   # from Vipps; "" when the plan did not give it
        "email": email,
        "created": old["created"] if old else stamp,
        "updated": stamp,
        "edits": old.get("edits", 0) + 1 if old else 0,
        "mailed": "",
        "link": bool(inv),        # signed up through the group's own link
    }
    if old and old.get("checked_in"):
        rec["checked_in"] = old["checked_in"]   # changing the group or e-mail later keeps the check-in
    if off:
        rec["back"] = stamp   # signed up again after deregistering on off["cancelled"]
        rec["cancelled_before"] = off.get("cancelled", "")
    save_person(rec)
    if off:
        s3.delete_object(Bucket=BUCKET, Key=off_key(pid))
    add_group(slug, group)
    if last_hour < MAIL_PER_HOUR:
        result = send_mail(rec, updated=bool(old) and old.get("mailed") != "")
    else:
        result = "later"
    if result != "later":
        mailed(rec, result)
        save_person(rec)
    print(json.dumps({"saved": "changed" if old else "back" if off else "new", "group": slug, "link": bool(inv), "mail": result}))
    return reply(200 if old else 201, {"ok": True, "created": not old, "email_sent": result == "sent",
                                       "email": result, "me": mine(rec)})


def sign_off(event):
    """Deregisters the person logged in: the sign-up moves to OFF and the ticket stops working. Asking
    again after that answers the same, so the page may retry."""
    who = who_is(body_json(event))
    if not who:
        return reply(401, {"error": "vipps_required"})
    global _count
    pid = person_id(who["sub"])
    rec = load(person_key(pid))
    if not rec:
        off = load(off_key(pid))
        if off:
            return reply(200, {"ok": True, "off": gone(off), "email": "none"})
        return reply(404, {"error": "none"})
    if rec.get("checked_in"):
        return reply(409, {"error": "checked_in"})
    rec["cancelled"] = now()
    save_person(rec, off_key(pid))        # first the copy, then the ticket goes: never neither
    s3.delete_object(Bucket=BUCKET, Key=person_key(pid))
    _count = (0.0, 0, 0)                  # the place is free now
    last_hour = ticket_count(fresh=True)[1]
    result = send_mail(rec, updated=False, bye=True) if last_hour < MAIL_PER_HOUR else "later"
    print(json.dumps({"cancelled": 1, "group": group_of(rec)[0], "mail": result}))
    return reply(200, {"ok": True, "off": gone(rec), "email": result})


def is_admin(event):
    auth = (event.get("headers") or {}).get("authorization", "")
    given = auth[7:] if auth.lower().startswith("bearer ") else ""
    return bool(ADMIN_KEY) and hmac.compare_digest(given.encode(), ADMIN_KEY.encode())


def admin(event):
    if not is_admin(event):
        return reply(401, {"error": "unauthorised"})
    people = []
    for r in load_all(PEOPLE):
        slug, name = group_of(r)
        people.append(dict({k: v for k, v in r.items() if k != "id"}, ticket=ticket_no(r["id"]), group=name, group_slug=slug))
    here = {p["ticket"] for p in people}
    off = []
    for r in load_all(OFF):
        if ticket_no(r["id"]) in here:
            continue   # signed up again; the old copy was not cleared away yet
        slug, name = group_of(r)
        off.append(dict({k: v for k, v in r.items() if k != "id"}, ticket=ticket_no(r["id"]), group=name, group_slug=slug))
    old = [{k: v for k, v in r.items() if k not in ("token_hash", "vipps")} for r in load_all(OLD)]
    links = [{"name": g["name"], "slug": g["slug"], "school": g.get("school", ""), "contact": g.get("contact", ""),
              "logo": bool(g.get("logo")), "link": f"{PAGE}?g={t}"} for t, g in invites(fresh=True)[0].items()]
    return reply(200, {"ok": True, "open": is_open(), "people": people, "off": off, "old": old,
                       "links": sorted(links, key=lambda g: g["name"].lower())})


def check_in(event):
    """A ticket scanned at the door: ok (checked in now), used (checked in before, with when),
    cancelled (the person deregistered, with when), or invalid (not a ticket of ours, or the sign-up is gone)."""
    if not is_admin(event):
        return reply(401, {"error": "unauthorised"})
    pid = ticket_pid(body_json(event).get("t"))
    rec = load(person_key(pid)) if pid else None
    off = load(off_key(pid)) if pid and not rec else None
    if off:
        who = {k: off.get(k, "") for k in ("name", "phone", "born")}
        print(json.dumps({"check_in": "cancelled"}))
        return reply(200, dict(who, ok=True, status="cancelled", group=group_of(off)[1], ticket=ticket_no(pid),
                               cancelled=off.get("cancelled", "")))
    if not rec:
        print(json.dumps({"check_in": "invalid"}))
        return reply(200, {"ok": True, "status": "invalid"})
    who = {k: rec.get(k, "") for k in ("name", "phone", "born")}
    who["group"] = group_of(rec)[1]
    who["ticket"] = ticket_no(pid)
    if rec.get("checked_in"):
        print(json.dumps({"check_in": "used"}))
        return reply(200, dict(who, ok=True, status="used", checked_in=rec["checked_in"]))
    rec["checked_in"] = now()
    save_person(rec)
    print(json.dumps({"check_in": "ok"}))
    return reply(200, dict(who, ok=True, status="ok", checked_in=rec["checked_in"]))


def lambda_handler(event, context):
    if event.get("source") == "aws.events":   # the EventBridge rule; a web request cannot set this
        return send_waiting(context)
    http = (event.get("requestContext") or {}).get("http") or {}
    method = http.get("method", "GET")
    path = (event.get("rawPath") or "/").rstrip("/") or "/"
    try:
        if path == "/status" and method == "GET":
            out = {"open": is_open(), "vipps": vipps_on(), "full": is_full()}
            if "g" in query(event):
                out["invite"] = public(invite(query(event)["g"]))
            return reply(200, out)
        if path == "/logo" and method == "GET":
            return logo(event)
        if path == "/vipps/start" and method == "GET":
            return vipps_start(event)
        if path == "/vipps/login" and method == "POST":
            return vipps_login(event)
        if path == "/meg" and method == "POST":
            return meg(event)
        if path == "/pamelding" and method == "POST":
            return sign_up(event)
        if path == "/avmelding" and method == "POST":
            return sign_off(event)
        if path == "/liste" and method == "GET":
            return admin(event)
        if path == "/sjekk" and method == "POST":
            return check_in(event)
        return reply(404, {"error": "no_route"})
    except ValueError as e:
        return reply(400, {"error": str(e)})
    except Exception as e:  # noqa: BLE001
        print(json.dumps({"error": type(e).__name__, "detail": str(e)[:500], "path": path}))
        return reply(500, {"error": "server"})
