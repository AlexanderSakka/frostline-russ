"""The julefest groups' own links (Alexander, 2026-12-12): each russ group gets a link with a random
token, SITE/julefest?g=<token>, and the page then shows that group's logo (or its name) and sets the
group itself. The groups, tokens, contacts and logos live in the bucket (INVITES and inv/logo/), never
in this repo: the repo is public, and a group's logo may not be revealed yet.

Run with python3.14 (it has boto3) and AWS credentials that can write the bucket:

  python3.14 invites.py list                  every group: name, school, contact, logo, link
  python3.14 invites.py add NAME [--slug S] [--school X] [--contact Y] [--alias S2 ...] [--logo FILE]
                                              a new group with a new link; with the slug of one that
                                              exists, changes that one and keeps its link
  python3.14 invites.py logo SLUG FILE        sets a group's logo (PNG, JPEG or WebP); FILE "-" removes it
  python3.14 invites.py named SLUG on|off     on: the name shows under the logo too (a logo with no name
                                              in it, like Baboobshka's); off (default): only the logo
  python3.14 invites.py new-link SLUG         a new link for a group; the old one stops working
  python3.14 invites.py remove SLUG           the link stops working (the group's sign-ups stay)
  python3.14 invites.py md FILE               the links as a Markdown list, to send out

The Lambda reads the file again within GROUPS_TTL (a minute). Aliases are other slugs people have
typed for the group on the plain page ("cape-town" for Capetown): those sign-ups count as the group's.
"""
import argparse
import hashlib
import json
import pathlib
import secrets
import sys

import boto3

sys.path.insert(0, str(pathlib.Path(__file__).parent))
from lambda_function import BUCKET, INVITES, PAGE, slugify  # noqa: E402

ALPHABET = "abcdefghjkmnpqrstuvwxyz23456789"   # no 0/o, 1/l/i: read out loud or typed, it still works
TYPES = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp"}
s3 = boto3.client("s3", region_name="eu-north-1")


def token():
    return "".join(secrets.choice(ALPHABET) for _ in range(10))


def read():
    try:
        return json.loads(s3.get_object(Bucket=BUCKET, Key=INVITES)["Body"].read()).get("groups", [])
    except s3.exceptions.NoSuchKey:
        return []


def write(groups):
    groups.sort(key=lambda g: g["name"].lower())
    s3.put_object(Bucket=BUCKET, Key=INVITES, ContentType="application/json; charset=utf-8",
                  Body=json.dumps({"groups": groups}, ensure_ascii=False, indent=1).encode())


def find(groups, slug):
    for g in groups:
        if g["slug"] == slug:
            return g
    sys.exit(f"no group with the slug {slug!r}")


def set_logo(g, path):
    if path == "-":
        g["logo"], g["logo_v"] = "", ""
        return
    p = pathlib.Path(path)
    kind = TYPES.get(p.suffix.lower()) or sys.exit(f"not a PNG, JPEG or WebP: {p}")
    raw = p.read_bytes()
    key = f"inv/logo/{g['slug']}{p.suffix.lower()}"
    s3.put_object(Bucket=BUCKET, Key=key, Body=raw, ContentType=kind)
    g["logo"], g["logo_v"] = key, hashlib.sha256(raw).hexdigest()[:10]


def link(g):
    return f"{PAGE}?g={g['token']}"


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list")
    a = sub.add_parser("add")
    a.add_argument("name")
    a.add_argument("--slug")
    a.add_argument("--school", default=None)
    a.add_argument("--contact", default=None)
    a.add_argument("--alias", action="append", default=[])
    a.add_argument("--logo")
    lg = sub.add_parser("logo")
    lg.add_argument("slug")
    lg.add_argument("file")
    nm = sub.add_parser("named")
    nm.add_argument("slug")
    nm.add_argument("state", choices=["on", "off"])
    sub.add_parser("new-link").add_argument("slug")
    sub.add_parser("remove").add_argument("slug")
    sub.add_parser("md").add_argument("file")
    args = ap.parse_args()

    groups = read()
    if args.cmd == "list":
        for g in groups:
            print(f"{g['name']:<26} {g.get('school', ''):<10} {g.get('contact', ''):<22} "
                  f"{('logo+name' if g.get('named') else 'logo') if g.get('logo') else '':<9}  {link(g)}")
        print(f"{len(groups)} groups, {sum(bool(g.get('logo')) for g in groups)} with a logo")
        return
    if args.cmd == "md":
        lines = ["# Frostlines julefest: lenkene til gruppene", "",
                 "Hver gruppe har sin egen lenke. Send den bare til den gruppen.", ""]
        for g in groups:
            who = " · ".join(x for x in (g.get("school"), g.get("contact")) if x)
            lines.append(f"- **{g['name']}**{f' ({who})' if who else ''}: {link(g)}")
        pathlib.Path(args.file).write_text("\n".join(lines) + "\n")
        print(f"wrote {len(groups)} links to {args.file}")
        return
    if args.cmd == "add":
        slug = args.slug or slugify(args.name)
        g = next((x for x in groups if x["slug"] == slug), None)
        taken = {x["token"] for x in groups}
        if not g:
            g = {"token": token(), "slug": slug, "name": args.name, "school": "", "contact": "",
                 "logo": "", "logo_v": "", "aliases": []}
            while g["token"] in taken:
                g["token"] = token()
            groups.append(g)
        g["name"] = args.name
        if args.school is not None:
            g["school"] = args.school
        if args.contact is not None:
            g["contact"] = args.contact
        g["aliases"] = sorted(set(g.get("aliases", [])) | {slugify(x) for x in args.alias} - {slug})
        if args.logo:
            set_logo(g, args.logo)
    elif args.cmd == "logo":
        g = find(groups, args.slug)
        set_logo(g, args.file)
    elif args.cmd == "named":
        g = find(groups, args.slug)
        g["named"] = args.state == "on"
    elif args.cmd == "new-link":
        g = find(groups, args.slug)
        g["token"] = token()
    elif args.cmd == "remove":
        groups.remove(find(groups, args.slug))
    write(groups)
    if args.cmd != "remove":
        print(f"{g['name']}: {link(g)}{'  (logo)' if g.get('logo') else ''}")


if __name__ == "__main__":
    main()
