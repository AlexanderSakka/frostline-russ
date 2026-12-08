"""Julebord påmelding: the backend behind frostlinenorge.no/julebord (Frostlines julebord, "Årets aller aller siste
happening."; built as "Pulebord" on 2026-12-08 and renamed the same day, which is
why the AWS names below still say pulebord).

One sign-up per russ group. Each is a JSON file in S3 (BUCKET, key reg/<slug>.json; the bucket
is versioned, so an edit never loses the list before it). The group's contact gets a
confirmation from post@frostlinenorge.no over the mailbox's own SMTP, with a link that opens the
form filled in so they can change the list; NOTIFY gets a copy of every sign-up and change.

Runs as the Lambda function "frostline-pulebord" (eu-north-1, python3.13, stdlib + boto3 only)
behind a Function URL. CORS is set on the URL config, not here. See README.md beside this file.

Routes:
  GET  /status            {open}
  POST /pamelding         new sign-up; 409 {error: "taken"} when the group is already signed up
  GET  /pamelding/<slug>  one sign-up; header X-Token: the edit token from the e-mail
  PUT  /pamelding/<slug>  replace contact and people; same header
  GET  /liste             every sign-up; header Authorization: Bearer <ADMIN_KEY>
  GET  /vipps/start       {url, state}: where to send the browser to log in with Vipps
  POST /vipps/login       {code, state} from Vipps' redirect -> {pass, name, phone}

Vipps login (on when the env VIPPS is "1"): a new sign-up needs a pass from /vipps/login, and its
contact name and phone are the ones Vipps verified, not what the page sends. The keys are the SSM
SecureString VIPPS_PARAM, JSON {client_id, client_secret, subscription_key, msn}, from the sales
unit in portal.vippsmobilepay.com; Vipps redirects back to SITE/julebord, which must be registered
there exactly. Edits through the e-mail link need no Vipps.
"""
import base64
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
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from email.message import EmailMessage
from email.utils import formataddr, formatdate, make_msgid

import boto3
from botocore.exceptions import ClientError, ParamValidationError

BUCKET = os.environ.get("BUCKET", "frostline-pulebord")
PREFIX = "reg/"
ADMIN_KEY = os.environ.get("ADMIN_KEY", "")
SITE = os.environ.get("SITE", "https://frostlinenorge.no")
NOTIFY = [a.strip() for a in os.environ.get("NOTIFY", "post@frostlinenorge.no").split(",") if a.strip()]
CLOSES_AT = os.environ.get("CLOSES_AT", "")  # ISO 8601, e.g. 2027-04-20T23:59:00+02:00
CLOSED = os.environ.get("CLOSED", "") == "1"
EVENT = "Frostlines julebord"
TAGLINE = '"Årets aller aller siste happening."'
WHEN = "Sandvika, 19. desember kl. 22:00"   # place, date and start, shown under the event name in the e-mail
DRESS = "Dresscode: pent/julebord"          # and under that

SMTP_HOST = "mail.frostlinenorge.no"
SMTP_PORT = 465
SMTP_USER = "post@frostlinenorge.no"
SMTP_PARAM = os.environ.get("SMTP_PARAM", "/frostline/post-smtp-password")
FROM_NAME = "Frostline"
LOGO_URL = "https://frostlinenorge.no/cdn/shop/t/2/assets/frostline-logo-navy-email.png"

VIPPS = os.environ.get("VIPPS", "") == "1"
VIPPS_PARAM = os.environ.get("VIPPS_PARAM", "/frostline/vipps-login")
VIPPS_BASE = os.environ.get("VIPPS_BASE", "https://api.vipps.no")  # https://apitest.vipps.no with test keys
VIPPS_REDIRECT = f"{SITE}/julebord"
VIPPS_SCOPE = "openid name phoneNumber"
PASS_HOURS = 6   # how long a Vipps login lasts on the page before it asks again

MAX_PEOPLE = 400
MAX_BODY = 64 * 1024
EMAIL_RE = re.compile(r"^[^@\s,;<>]+@[^@\s,;<>]+\.[A-Za-z]{2,}$")

s3 = boto3.client("s3")
ssm = boto3.client("ssm")
_smtp_password = None
_vipps = None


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


def token_hash(token):
    return hashlib.sha256(token.encode()).hexdigest()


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


def validate(data, group_required=True):
    """Returns (fields, errors). errors maps a field name to a short code the page translates."""
    errors = {}
    group = clean(data.get("group"), 60)
    contact = data.get("contact") if isinstance(data.get("contact"), dict) else {}
    name = clean(contact.get("name"), 80)
    email = clean(contact.get("email"), 120).lower()
    phone = clean(contact.get("phone"), 30)
    raw_people = data.get("people") if isinstance(data.get("people"), list) else []
    people = [p for p in (clean(p, 80) for p in raw_people[: MAX_PEOPLE + 1]) if p]

    if group_required and (len(group) < 2 or not slugify(group)):
        errors["group"] = "required"
    if len(name) < 2:
        errors["name"] = "required"
    if not EMAIL_RE.match(email):
        errors["email"] = "invalid"
    digits = re.sub(r"\D", "", phone)
    if not 8 <= len(digits) <= 15 or re.search(r"[^\d\s+().-]", phone):
        errors["phone"] = "invalid"
    if not people:
        errors["people"] = "required"
    elif len(people) > MAX_PEOPLE:
        errors["people"] = "too_many"
    return {"group": group, "contact": {"name": name, "email": email, "phone": phone}, "people": people}, errors


def public(rec):
    return {k: v for k, v in rec.items() if k != "token_hash"}


# ---------- storage ----------

def key(slug):
    return f"{PREFIX}{slug}.json"


def load(slug):
    try:
        obj = s3.get_object(Bucket=BUCKET, Key=key(slug))
    except ClientError as e:
        if e.response["Error"]["Code"] in ("NoSuchKey", "404"):
            return None
        raise
    return json.loads(obj["Body"].read())


def save(rec, create=False):
    body = json.dumps(rec, ensure_ascii=False, indent=1).encode()
    args = dict(Bucket=BUCKET, Key=key(rec["slug"]), Body=body, ContentType="application/json; charset=utf-8")
    if not create:
        s3.put_object(**args)
        return True
    try:
        s3.put_object(IfNoneMatch="*", **args)
        return True
    except ParamValidationError:  # an older botocore without conditional writes
        if load(rec["slug"]) is not None:
            return False
        s3.put_object(**args)
        return True
    except ClientError as e:
        if e.response["Error"]["Code"] in ("PreconditionFailed", "ConditionalRequestConflict"):
            return False
        raise


def load_all():
    keys = []
    for page in s3.get_paginator("list_objects_v2").paginate(Bucket=BUCKET, Prefix=PREFIX):
        keys += [o["Key"] for o in page.get("Contents", []) if o["Key"].endswith(".json")]
    with concurrent.futures.ThreadPoolExecutor(max_workers=16) as pool:
        recs = list(pool.map(lambda k: json.loads(s3.get_object(Bucket=BUCKET, Key=k)["Body"].read()), keys))
    return sorted(recs, key=lambda r: r.get("created", ""))


# ---------- e-mail ----------

def smtp_password():
    global _smtp_password
    if _smtp_password is None:
        _smtp_password = ssm.get_parameter(Name=SMTP_PARAM, WithDecryption=True)["Parameter"]["Value"]
    return _smtp_password


def persons(n):
    return f"{n} person" if n == 1 else f"{n} personer"


def edit_link(slug, token):
    return f"{SITE}/julebord#endre={slug}.{token}"


def confirmation(rec, token, updated):
    group, people, contact = rec["group"], rec["people"], rec["contact"]
    first = contact["name"].split(" ")[0]
    link = edit_link(rec["slug"], token)
    if updated:
        subject = f"{EVENT}: listen til {group} er oppdatert"
        lead = f"Listen til {group} er oppdatert. Dere er {persons(len(people))}:"
    else:
        subject = f"{EVENT}: {group} er påmeldt"
        lead = f"{group} er påmeldt {EVENT} med {persons(len(people))}:"
    numbered = "\n".join(f"{i}. {p}" for i, p in enumerate(people, 1))
    plain = (
        f"{EVENT}\n{WHEN}\n{DRESS}\n\nHei {first},\n\n{lead}\n\n{numbered}\n\n"
        f"Kontaktperson: {contact['name']}, {contact['phone']}\n\n"
        f"Endre listen: {link}\n\nFrostline\nfrostlinenorge.no\n"
    )
    e = html.escape
    rows = "".join(
        f'<tr><td style="padding:3px 12px 3px 0;color:#8e8e97;text-align:right;vertical-align:top">{i}</td>'
        f'<td style="padding:3px 0">{e(p)}</td></tr>'
        for i, p in enumerate(people, 1)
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
<p style="margin:0 0 16px 0;font-weight:bold">{e(lead)}</p>
<table role="presentation" cellpadding="0" cellspacing="0" style="border-collapse:collapse;margin:0 0 18px 0;font-size:15px">{rows}</table>
<p style="margin:0 0 22px 0;color:#52525b">Kontaktperson: {e(contact['name'])}, {e(contact['phone'])}</p>
<a href="{e(link)}" style="display:inline-block;padding:12px 22px;border-radius:999px;background:#09090b;color:#fff;font-weight:bold;text-decoration:none">Endre listen</a>
</div>
<p style="margin:18px 0 0 0;font-size:13px;color:#8e8e97">Frostline · <a href="{SITE}" style="color:#8e8e97">frostlinenorge.no</a></p>
</div></body></html>"""
    return subject, plain, rich


def notice(rec, updated):
    c = rec["contact"]
    head = "Endret" if updated else "Ny påmelding"
    subject = f"Julebord, {head.lower()}: {rec['group']} ({len(rec['people'])})"
    numbered = "\n".join(f"{i}. {p}" for i, p in enumerate(rec["people"], 1))
    plain = (
        f"{head}: {rec['group']}, {persons(len(rec['people']))}\n\n"
        f"Kontakt: {c['name']}\nTelefon: {c['phone']}\nE-post: {c['email']}\n\n{numbered}\n\n"
        f"Hele listen: {SITE}/julebord-liste\n"
    )
    return subject, plain


def message(to, subject, plain, rich=None, reply_to=None):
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
    return m


def send_mail(rec, token, updated):
    """Returns True when the server accepted the confirmation. Never raises: the sign-up is saved."""
    try:
        subject, plain, rich = confirmation(rec, token, updated)
        msgs = [message(rec["contact"]["email"], subject, plain, rich)]
        nsub, nplain = notice(rec, updated)
        msgs += [message(a, nsub, nplain, reply_to=rec["contact"]["email"]) for a in NOTIFY]
        with smtplib.SMTP_SSL(SMTP_HOST, SMTP_PORT, context=ssl.create_default_context(), timeout=12) as s:
            s.login(SMTP_USER, smtp_password())
            refused = s.send_message(msgs[0])
            for m in msgs[1:]:
                try:
                    s.send_message(m)
                except smtplib.SMTPException as e:
                    print(json.dumps({"notify_failed": str(e)[:300]}))
        print(json.dumps({"mail": "sent", "slug": rec["slug"], "refused": list(refused)}))
        return not refused
    except Exception as e:  # noqa: BLE001
        print(json.dumps({"mail_failed": type(e).__name__, "detail": str(e)[:300], "slug": rec["slug"]}))
        return False


# ---------- Vipps login ----------

def vipps_on():
    return VIPPS and bool(ADMIN_KEY)


def vipps_conf():
    global _vipps
    if _vipps is None:
        _vipps = json.loads(ssm.get_parameter(Name=VIPPS_PARAM, WithDecryption=True)["Parameter"]["Value"])
    return _vipps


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


def vipps_start(event):
    if not vipps_on():
        return reply(404, {"error": "vipps_off"})
    c = vipps_conf()
    state = sign({"k": "state", "n": secrets.token_urlsafe(9), "exp": in_seconds(900)})
    q = urllib.parse.urlencode({"client_id": c["client_id"], "response_type": "code", "scope": VIPPS_SCOPE,
                                "state": state, "redirect_uri": VIPPS_REDIRECT})
    return reply(200, {"ok": True, "state": state,
                       "url": f"{VIPPS_BASE}/access-management-1.0/access/oauth2/auth?{q}"})


def vipps_login(event):
    if not vipps_on():
        return reply(404, {"error": "vipps_off"})
    data = body_json(event)
    code = clean(data.get("code"), 2000)
    if not code or not unsign(data.get("state"), "state"):
        return reply(400, {"error": "vipps_state"})
    c = vipps_conf()
    basic = base64.b64encode(f"{c['client_id']}:{c['client_secret']}".encode()).decode()
    form = urllib.parse.urlencode({"grant_type": "authorization_code", "code": code,
                                   "redirect_uri": VIPPS_REDIRECT}).encode()
    st, tok = vipps_http("POST", f"{VIPPS_BASE}/access-management-1.0/access/oauth2/token",
                         dict(vipps_headers(c), **{"Authorization": f"Basic {basic}",
                              "Content-Type": "application/x-www-form-urlencoded"}), form)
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
    p = sign({"k": "pass", "sub": info["sub"], "name": name, "phone": phone, "exp": in_seconds(PASS_HOURS * 3600)})
    print(json.dumps({"vipps_login": "ok"}))
    return reply(200, {"ok": True, "pass": p, "name": name, "phone": phone})


# ---------- routes ----------

def create(event):
    if not is_open():
        return reply(403, {"error": "closed"})
    data = body_json(event)
    if clean(data.get("website"), 200):  # the honeypot field people never see
        return reply(200, {"ok": True, "slug": "x", "token": "x", "email_sent": True})
    who = None
    if vipps_on():
        who = unsign(data.get("vipps"), "pass")
        if not who:
            return reply(401, {"error": "vipps_required"})
        contact = data.get("contact") if isinstance(data.get("contact"), dict) else {}
        data["contact"] = dict(contact, name=who["name"], phone=who["phone"])
    fields, errors = validate(data)
    if errors:
        return reply(400, {"error": "invalid", "fields": errors})
    token = secrets.token_urlsafe(18)
    stamp = now()
    rec = {
        "event": EVENT,
        "slug": slugify(fields["group"]),
        "group": fields["group"],
        "contact": fields["contact"],
        "people": fields["people"],
        "created": stamp,
        "updated": stamp,
        "edits": 0,
        "token_hash": token_hash(token),
    }
    if who:
        rec["vipps"] = {"sub": who["sub"], "at": stamp}   # name and phone came from Vipps
    if not save(rec, create=True):
        return reply(409, {"error": "taken", "group": (load(rec["slug"]) or {}).get("group", fields["group"])})
    sent = send_mail(rec, token, updated=False)
    print(json.dumps({"created": rec["slug"], "people": len(rec["people"])}))
    return reply(201, {"ok": True, "slug": rec["slug"], "token": token, "group": rec["group"],
                       "count": len(rec["people"]), "email": rec["contact"]["email"], "email_sent": sent})


def authorised(event, slug):
    token = (event.get("headers") or {}).get("x-token", "")
    rec = load(slug) if re.fullmatch(r"[a-z0-9-]{1,60}", slug or "") else None
    if not rec or not token or not hmac.compare_digest(rec.get("token_hash", ""), token_hash(token)):
        return None, None
    return rec, token


def fetch(event, slug):
    rec, _ = authorised(event, slug)
    if not rec:
        return reply(404, {"error": "not_found"})
    return reply(200, {"ok": True, "registration": public(rec), "open": is_open()})


def update(event, slug):
    rec, token = authorised(event, slug)
    if not rec:
        return reply(404, {"error": "not_found"})
    if not is_open():
        return reply(403, {"error": "closed"})
    data = body_json(event)
    if rec.get("vipps"):  # the name and phone Vipps verified stay; the e-mail can change
        contact = data.get("contact") if isinstance(data.get("contact"), dict) else {}
        data["contact"] = dict(contact, name=rec["contact"]["name"], phone=rec["contact"]["phone"])
    fields, errors = validate(data, group_required=False)
    if errors:
        return reply(400, {"error": "invalid", "fields": errors})
    rec.update(contact=fields["contact"], people=fields["people"], updated=now(), edits=rec.get("edits", 0) + 1)
    save(rec)
    sent = send_mail(rec, token, updated=True)
    print(json.dumps({"updated": slug, "people": len(rec["people"])}))
    return reply(200, {"ok": True, "slug": slug, "token": token, "group": rec["group"],
                       "count": len(rec["people"]), "email": rec["contact"]["email"], "email_sent": sent})


def admin(event):
    auth = (event.get("headers") or {}).get("authorization", "")
    given = auth[7:] if auth.lower().startswith("bearer ") else ""
    if not ADMIN_KEY or not hmac.compare_digest(given.encode(), ADMIN_KEY.encode()):
        return reply(401, {"error": "unauthorised"})
    recs = [public(r) for r in load_all()]
    return reply(200, {"ok": True, "open": is_open(), "groups": recs,
                       "people": sum(len(r["people"]) for r in recs)})


def lambda_handler(event, context):
    http = (event.get("requestContext") or {}).get("http") or {}
    method = http.get("method", "GET")
    path = (event.get("rawPath") or "/").rstrip("/") or "/"
    try:
        if path == "/status" and method == "GET":
            return reply(200, {"open": is_open(), "vipps": vipps_on()})
        if path == "/vipps/start" and method == "GET":
            return vipps_start(event)
        if path == "/vipps/login" and method == "POST":
            return vipps_login(event)
        if path == "/pamelding" and method == "POST":
            return create(event)
        m = re.fullmatch(r"/pamelding/([^/]+)", path)
        if m and method == "GET":
            return fetch(event, m.group(1))
        if m and method == "PUT":
            return update(event, m.group(1))
        if path == "/liste" and method == "GET":
            return admin(event)
        return reply(404, {"error": "no_route"})
    except ValueError as e:
        return reply(400, {"error": str(e)})
    except Exception as e:  # noqa: BLE001
        print(json.dumps({"error": type(e).__name__, "detail": str(e)[:500], "path": path}))
        return reply(500, {"error": "server"})
