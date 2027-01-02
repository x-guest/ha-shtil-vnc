import gzip
import json
import requests
from requests.auth import HTTPDigestAuth
from flask import Flask, request, Response, redirect

app = Flask(__name__)

with open("/data/options.json", "r", encoding="utf-8") as f:
    opts = json.load(f)

SHTYL_IP = opts.get("shtyl_ip") or "192.168.2.101"
SHTYL_PORT = opts.get("shtyl_port") or 80
SHTYL_USER = opts.get("shtyl_user") or "user"
SHTYL_PASS = opts.get("shtyl_password") or "password"
BASE_URL = f"http://{SHTYL_IP}:{SHTYL_PORT}"

session = requests.Session()
session.auth = HTTPDigestAuth(SHTYL_USER, SHTYL_PASS)
session.headers.update({
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
    "Referer": f"{BASE_URL}/home.stm",
})

@app.route("/")
def root():
    ingress_prefix = request.headers.get("X-Ingress-Path", "").rstrip("/")
    return redirect(f"{ingress_prefix}/home.stm", code=302)

@app.route("/<path:path>", methods=["GET", "POST"])
def proxy(path):
    ingress_prefix = request.headers.get("X-Ingress-Path", "").rstrip("/")
    if "landing.stm" in path:
        return redirect(f"{ingress_prefix}/home.stm", code=302)

    target = f"{BASE_URL}/{path}"

    try:
        if request.method == "POST":
            resp = session.post(target, params=request.args, data=request.get_data(), timeout=10)
        else:
            resp = session.get(target, params=request.args, timeout=10)
    except Exception as e:
        return Response(f"Ошибка подключения к стабилизатору: {e}", status=502)

    content = resp.content
    if content[:2] == b"\x1f\x8b":
        try:
            content = gzip.decompress(content)
        except Exception:
            pass

    ctype = resp.headers.get("Content-Type", "text/html")
    if ingress_prefix and any(t in ctype for t in ("text/html", "text/css", "javascript")):
        prefix_b = ingress_prefix.encode("latin-1")
        for attr in (b'href="/', b'src="/', b'action="/', b"href='/", b"src='/", b"action='/"):
            content = content.replace(attr, attr[:-1] + prefix_b + b"/")

    return Response(content, status=resp.status_code, content_type=ctype)

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=8099)
