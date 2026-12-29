"""Gratis klær på konsept: the backend behind frostlinenorge.no/konsept (built 2026-12-27).

One form, one button: a person types their group and its area or school and presses the Vipps button. Only
groups with their release party in 2027 (YEARS; Alexander, 2026-12-27), so the page sends that year itself.
Vipps gives the name and phone (verified), so nobody types those. Group, area and year ride through the login in the signed state, and the entry is saved when Vipps sends the person back.

An entry is a JSON file in S3: BUCKET, key p/<id>.json, where id is a hash of the person's Vipps id, so
one person has one entry and entering again changes it. The bucket is versioned.

Two boxes since 2026-12-29 (Alexander): the terms must be ticked (terms_at: when), and a yes to offers by SMS and
phone is optional (contact, contact_at: when they said yes). The latest sign-up counts: leaving the second box
empty takes an earlier yes back. Contact them about offers only when "contact" is true.

Runs as the Lambda "frostline-konsept" (eu-north-1, python3.13, stdlib + boto3) behind a Function URL.
CORS is set on the URL config, not here. See README.md beside this file.

Routes:
  GET  /status   {open}
  POST /start    {group, area, year, terms, contact} -> {url, state}: where to send the browser to log in with Vipps
  POST /login    {code, state} from Vipps' redirect -> saves the entry -> {me: {name, group, area, year, terms, contact}}
  GET  /liste    every entry; header Authorization: Bearer <ADMIN_KEY>

Vipps: the same sales unit and keys as the julefest sign-up (SSM SecureString VIPPS_PARAM, stored with
_source/pulebord/vipps-keys.sh) and the same registered redirect URI, SITE/julebord. The state starts with
STATE_PREFIX, which is how julebord.html knows to pass the person on to /konsept and not /julefest.
"""
import base64
import concurrent.futures
import datetime as dt
import hashlib
import hmac
import json
import os
import re
import secrets
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request

import boto3
from botocore.exceptions import ClientError

BUCKET = os.environ.get("BUCKET", "frostline-konsept")
PEOPLE = "p/"
ADMIN_KEY = os.environ.get("ADMIN_KEY", "")
SITE = os.environ.get("SITE", "https://frostlinenorge.no")
CLOSES_AT = os.environ.get("CLOSES_AT", "")   # ISO 8601, e.g. 2027-01-31T23:59:00+01:00
CLOSED = os.environ.get("CLOSED", "") == "1"
YEARS = (2027,)                               # YEAR in konsept.html; change both together

VIPPS_PARAM = os.environ.get("VIPPS_PARAM", "/frostline/vipps-login")
VIPPS_BASE = os.environ.get("VIPPS_BASE", "https://api.vipps.no")
VIPPS_REDIRECT = f"{SITE}/julebord"           # registered in the Vipps portal
VIPPS_SCOPE = "openid name phoneNumber"
STATE_PREFIX = "konsept."
STATE_SECONDS = 900
KEYS_TTL = 600                                # seconds before the Vipps keys are read from SSM again
MAX_BODY = 16 * 1024

s3 = boto3.client("s3")
ssm = boto3.client("ssm")
_conf = (None, 0.0)


# ---------- helpers ----------

def reply(code, data):
    return {
        "statusCode": code,
        "headers": {"content-type": "application/json; charset=utf-8", "cache-control": "no-store"},
        "body": json.dumps(data, ensure_ascii=False),
    }


def log(**what):
    print(json.dumps(what, ensure_ascii=False))


def is_open():
    if CLOSED:
        return False
    # a CLOSES_AT that cannot be read is an error, not "open for ever"
    return not CLOSES_AT or dt.datetime.now(dt.timezone.utc) < dt.datetime.fromisoformat(CLOSES_AT)


def clean(s, limit):
    s = unicodedata.normalize("NFC", str(s or ""))
    s = re.sub(r"[\x00-\x1f\x7f]", " ", s)
    return re.sub(r"\s+", " ", s).strip()[:limit]


FOLD = str.maketrans({"æ": "ae", "ø": "o", "å": "a", "ä": "a", "ö": "o", "ü": "u", "ß": "ss"})


def slugify(name):
    """So "Bomba", "bomba " and "BOMBA" are one group on the list."""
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


# ---------- the signed state ----------

def b64(raw):
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def unb64(s):
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def signature(body):
    key = hmac.new(ADMIN_KEY.encode(), b"konsept-vipps-state", hashlib.sha256).digest()
    return b64(hmac.new(key, body.encode(), hashlib.sha256).digest())


def make_state(group, area, year, terms, contact):
    body = b64(json.dumps({"n": secrets.token_urlsafe(9), "exp": int(time.time()) + STATE_SECONDS,
                           "group": group, "area": area, "year": year,
                           "terms": terms, "contact": contact}, separators=(",", ":"), ensure_ascii=False).encode())
    return f"{STATE_PREFIX}{body}.{signature(body)}"


def read_state(state):
    """What make_state() put in, if the signature holds and it is not too old; else None."""
    state = str(state or "")
    if not state.startswith(STATE_PREFIX):
        return None
    body, _, sig = state[len(STATE_PREFIX):].partition(".")
    if not hmac.compare_digest(sig.encode(), signature(body).encode()):
        return None
    obj = json.loads(unb64(body))
    return obj if obj["exp"] > time.time() else None


# ---------- storage ----------

def person_key(sub):
    return f"{PEOPLE}{hashlib.sha256(f'konsept:{sub}'.encode()).hexdigest()[:32]}.json"


def load(key):
    try:
        return json.loads(s3.get_object(Bucket=BUCKET, Key=key)["Body"].read())
    except ClientError as e:
        if e.response["Error"]["Code"] in ("NoSuchKey", "404"):
            return None
        raise


def load_all():
    pages = s3.get_paginator("list_objects_v2").paginate(Bucket=BUCKET, Prefix=PEOPLE)
    keys = [o["Key"] for page in pages for o in page.get("Contents", [])]
    with concurrent.futures.ThreadPoolExecutor(max_workers=16) as pool:
        return sorted((r for r in pool.map(load, keys) if r), key=lambda r: r["created"])


# ---------- Vipps ----------

def vipps_conf(fresh=False):
    global _conf
    if fresh or _conf[0] is None or time.time() - _conf[1] > KEYS_TTL:
        value = ssm.get_parameter(Name=VIPPS_PARAM, WithDecryption=True)["Parameter"]["Value"]
        _conf = (json.loads(value), time.time())
    return _conf[0]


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
         "Vipps-System-Plugin-Name": "konsept", "Vipps-System-Plugin-Version": "1.0"}
    if c.get("msn"):
        h["Merchant-Serial-Number"] = str(c["msn"])
    return h


def vipps_token(code, c):
    basic = base64.b64encode(f"{c['client_id']}:{c['client_secret']}".encode()).decode()
    form = urllib.parse.urlencode({"grant_type": "authorization_code", "code": code,
                                   "redirect_uri": VIPPS_REDIRECT}).encode()
    return vipps_http("POST", f"{VIPPS_BASE}/access-management-1.0/access/oauth2/token",
                      dict(vipps_headers(c), **{"Authorization": f"Basic {basic}",
                           "Content-Type": "application/x-www-form-urlencoded"}), form)


def tidy_phone(raw):
    d = re.sub(r"\D", "", str(raw or ""))
    if len(d) == 10 and d.startswith("47"):
        return f"+47 {d[2:5]} {d[5:7]} {d[7:]}"
    return "+" + d if d else ""


# ---------- routes ----------

def start(event):
    if not is_open():
        return reply(403, {"error": "closed"})
    data = body_json(event)
    group, area, year = clean(data.get("group"), 60), clean(data.get("area"), 60), data.get("year")
    # one letter is enough for the area: Å is a place. No "area" or "terms" at all is a page from before they were added
    wrong = [k for k, bad in (("group", len(slugify(group)) < 2), ("area", "area" in data and not slugify(area)),
                              ("year", year not in YEARS), ("terms", "terms" in data and data["terms"] is not True)) if bad]
    if wrong:
        return reply(400, {"error": "invalid", "fields": wrong})
    state = make_state(group, area, year, data.get("terms") is True, data.get("contact") is True)
    q = urllib.parse.urlencode({"client_id": vipps_conf()["client_id"], "response_type": "code",
                                "scope": VIPPS_SCOPE, "state": state, "redirect_uri": VIPPS_REDIRECT})
    return reply(200, {"ok": True, "state": state,
                       "url": f"{VIPPS_BASE}/access-management-1.0/access/oauth2/auth?{q}"})


def login(event):
    if not is_open():
        return reply(403, {"error": "closed"})
    data = body_json(event)
    code, state = clean(data.get("code"), 2000), read_state(data.get("state"))
    if not code or not state:
        log(login="bad_state")
        return reply(400, {"error": "state"})
    c = vipps_conf()
    status, tok = vipps_token(code, c)
    if status in (400, 401) and tok.get("error") in ("invalid_client", "unauthorized_client", None):
        fresh = vipps_conf(fresh=True)   # the keys may have been changed with vipps-keys.sh
        if fresh != c:
            c = fresh
            status, tok = vipps_token(code, c)
    if status != 200 or not tok.get("access_token"):
        log(login="token_failed", status=status, error=tok.get("error"))
        return reply(502, {"error": "vipps"})
    h = dict(vipps_headers(c), Authorization=f"Bearer {tok['access_token']}")
    if c.get("subscription_key"):
        h["Ocp-Apim-Subscription-Key"] = c["subscription_key"]
    status, info = vipps_http("GET", f"{VIPPS_BASE}/vipps-userinfo-api/userinfo", h)
    name = clean(info.get("name") or f"{info.get('given_name', '')} {info.get('family_name', '')}", 80)
    phone = tidy_phone(info.get("phone_number"))
    if status != 200 or not info.get("sub") or not name or not phone:
        log(login="userinfo_failed", status=status, has=sorted(info)[:12])
        return reply(502, {"error": "vipps"})

    key = person_key(info["sub"])
    old = load(key)
    stamp = dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat()
    rec = {"name": name, "phone": phone, "group": state["group"], "group_slug": slugify(state["group"]),
           "area": state.get("area", ""), "year": state["year"], "created": old["created"] if old else stamp, "updated": stamp,
           "terms_at": stamp if state.get("terms") else None, "contact": state.get("contact") is True}
    rec["contact_at"] = ((old or {}).get("contact_at") or stamp) if rec["contact"] else None
    s3.put_object(Bucket=BUCKET, Key=key, ContentType="application/json; charset=utf-8",
                  Body=json.dumps(rec, ensure_ascii=False, indent=1).encode())
    log(login="changed" if old else "new", group=rec["group_slug"], year=rec["year"])
    return reply(200, {"ok": True, "me": dict({k: rec[k] for k in ("name", "group", "area", "year", "contact")}, terms=bool(rec["terms_at"]))})


def entries(event):
    auth = (event.get("headers") or {}).get("authorization", "")
    given = auth[7:] if auth.lower().startswith("bearer ") else ""
    if not ADMIN_KEY or not hmac.compare_digest(given.encode(), ADMIN_KEY.encode()):
        return reply(401, {"error": "unauthorised"})
    return reply(200, {"ok": True, "open": is_open(), "people": load_all()})


ROUTES = {
    ("GET", "/status"): lambda event: reply(200, {"open": is_open()}),
    ("POST", "/start"): start,
    ("POST", "/login"): login,
    ("GET", "/liste"): entries,
}


def lambda_handler(event, context):
    method = ((event.get("requestContext") or {}).get("http") or {}).get("method", "GET")
    path = (event.get("rawPath") or "/").rstrip("/")
    route = ROUTES.get((method, path))
    if not route:
        return reply(404, {"error": "no_route"})
    if not ADMIN_KEY:
        log(error="ADMIN_KEY is not set", path=path)   # it signs the state: never run without it
        return reply(500, {"error": "server"})
    try:
        return route(event)
    except ValueError as e:
        log(error="ValueError", detail=str(e)[:300], path=path)
        return reply(400, {"error": "bad_request"})
    except Exception as e:  # noqa: BLE001
        log(error=type(e).__name__, detail=str(e)[:500], path=path)
        return reply(500, {"error": "server"})
