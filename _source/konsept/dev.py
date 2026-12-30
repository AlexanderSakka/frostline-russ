"""Try /konsept on this Mac with no AWS and no real Vipps: python3.14 _source/konsept/dev.py [port]

Serves the site like _source/serve.py, runs lambda_function.py in this process under /api with the
entries in memory, and stands in for Vipps with a page where you pick who logs in. The list opens at
/konsept-liste#dev. Nothing is saved and nothing leaves the machine.
"""
import http.server, io, json, os, re, sys, types, urllib.parse

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
PORT = int(sys.argv[1]) if len(sys.argv) > 1 else 8766
ORIGIN = f"http://127.0.0.1:{PORT}"
WHO = {"1": ("Kari Nordmann", "4790000001"), "2": ("Ola Hansen", "4790000002"), "3": ("Åse Bjørk Ødegård", "4790000003")}


class ClientError(Exception):
    def __init__(self, code):
        self.response = {"Error": {"Code": code}}


class S3:
    files = {}

    def get_object(self, Bucket, Key):
        if Key not in self.files:
            raise ClientError("NoSuchKey")
        return {"Body": io.BytesIO(self.files[Key])}

    def put_object(self, Bucket, Key, Body, ContentType):
        self.files[Key] = Body

    def get_paginator(self, _):
        return types.SimpleNamespace(paginate=lambda Bucket, Prefix: [
            {"Contents": [{"Key": k} for k in self.files if k.startswith(Prefix)]}])


class SSM:
    def get_parameter(self, Name, WithDecryption):
        return {"Parameter": {"Value": '{"client_id":"dev","client_secret":"dev"}'}}


sys.modules["boto3"] = types.SimpleNamespace(client=lambda name: {"s3": S3(), "ssm": SSM()}[name])
sys.modules["botocore"] = types.ModuleType("botocore")
sys.modules["botocore.exceptions"] = types.SimpleNamespace(ClientError=ClientError)
os.environ.update(ADMIN_KEY="dev-sign", LIST_KEY="dev", SITE=ORIGIN, VIPPS_BASE=ORIGIN + "/vipps")
sys.path.insert(0, HERE)
import lambda_function as fn  # noqa: E402


def fake_vipps(method, url, headers, data=None):
    if url.endswith("/token"):
        code = urllib.parse.parse_qs(data.decode())["code"][0]
        return (200, {"access_token": code}) if code in WHO else (400, {"error": "invalid_grant"})
    who = headers["Authorization"].split()[1]
    return 200, {"sub": "dev-" + who, "name": WHO[who][0], "phone_number": WHO[who][1]}


fn.vipps_http = fake_vipps


class Dev(http.server.SimpleHTTPRequestHandler):
    def __init__(self, *a, **k):
        super().__init__(*a, directory=ROOT, **k)

    def out(self, code, kind, body):
        self.send_response(code)
        self.send_header("content-type", kind)
        self.send_header("content-length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def api(self):
        raw = self.rfile.read(int(self.headers.get("content-length") or 0)).decode()
        r = fn.lambda_handler({"requestContext": {"http": {"method": self.command}}, "body": raw,
                               "rawPath": self.path.partition("?")[0][4:],
                               "headers": {k.lower(): v for k, v in self.headers.items()}}, None)
        self.out(r["statusCode"], "application/json", r["body"].encode())

    def do_POST(self):
        self.api()

    def do_GET(self):
        path, _, query = self.path.partition("?")
        if path.startswith("/api/"):
            return self.api()
        if path.startswith("/vipps/"):
            q = {k: v[0] for k, v in urllib.parse.parse_qs(query).items()}
            to = lambda **p: f'{q["redirect_uri"]}?{urllib.parse.urlencode(dict(p, state=q["state"]))}'
            links = [f'<p><a href="{to(code=k)}">{n}</a>' for k, (n, _) in WHO.items()]
            links += [f'<p><a href="{to(error="access_denied")}">Avbryt</a>', f'<p><a href="{to(code="9")}">Feil kode</a>']
            return self.out(200, "text/html; charset=utf-8", ("<h1>Test-Vipps</h1>" + "".join(links)).encode())
        name = path.strip("/")
        if name in ("konsept", "konsept-liste"):   # the pages, talking to this process
            page = open(os.path.join(ROOT, name + ".html"), encoding="utf-8").read()
            page = re.sub(r"var API='[^']*'", "var API='/api'", page)
            return self.out(200, "text/html; charset=utf-8", page.encode())
        if name and not os.path.exists(os.path.join(ROOT, name)) and os.path.exists(os.path.join(ROOT, name + ".html")):
            self.path = f"/{name}.html" + (f"?{query}" if query else "")
        super().do_GET()


print(f"{ORIGIN}/konsept", flush=True)
http.server.ThreadingHTTPServer(("127.0.0.1", PORT), Dev).serve_forever()
