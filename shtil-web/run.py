import json
import os
import requests
from requests.auth import HTTPDigestAuth, HTTPBasicAuth
from flask import Flask, request, Response

app = Flask(__name__)

with open("/data/options.json", "r", encoding="utf-8") as f:
    opts = json.load(f)

SHTIL_IP = opts.get("shtil_ip") or "192.168.2.101"
SHTIL_PORT = opts.get("shtil_port") or 80
SHTIL_USER = opts.get("shtil_user") or "user"
SHTIL_PASS = opts.get("shtil_password") or "password"
BASE_URL = f"http://{SHTIL_IP}:{SHTIL_PORT}"

session = requests.Session()
session.headers.update({"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"})

def detect_auth():
    try:
        r = session.get(f"{BASE_URL}/index.html", timeout=5)
        www = r.headers.get("WWW-Authenticate", "").lower()
        if "digest" in www:
            return HTTPDigestAuth(SHTIL_USER, SHTIL_PASS)
    except Exception:
        pass
    return HTTPBasicAuth(SHTIL_USER, SHTIL_PASS)

session.auth = detect_auth()

@app.route("/", defaults={"path": "index.html"}, methods=["GET", "POST"])
@app.route("/<path:path>", methods=["GET", "POST"])
def proxy(path):
    if not path:
        path = "index.html"
    target = f"{BASE_URL}/{path}"
    ingress_prefix = request.headers.get("X-Ingress-Path", "").rstrip("/")

    try:
        if request.method == "POST":
            resp = session.post(target, params=request.args, data=request.get_data(), timeout=10)
        else:
            resp = session.get(target, params=request.args, timeout=10)
    except Exception as e:
        return Response(f"Ошибка подключения к стабилизатору: {e}", status=502)

    ctype = resp.headers.get("Content-Type", "text/html")
    content = resp.content

    if ingress_prefix and any(t in ctype for t in ("text/html", "text/css", "javascript")):
        text = resp.text
        for attr in ('href="/', 'src="/', 'action="/', "href='/", "src='/", "action='/"):
            text = text.replace(attr, attr[:-1] + ingress_prefix + "/")
        content = text.encode("utf-8")

    return Response(content, status=resp.status_code, content_type=ctype)

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=8099)
