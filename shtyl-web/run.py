import gzip
import json
import requests
from requests.auth import HTTPDigestAuth
from flask import Flask, request, Response, redirect

app = Flask(__name__)

with open("/data/options.json", "r", encoding="utf-8") as f:
    opts = json.load(f)

SHTYL_IP = opts.get("shtyl_ip") or "192.168.2.101"
SHTYL_PORT = opts.get("shtyl_port") or opts.get("shtil_port") or 80
AUTO_LOGIN = opts.get("auto_login", True)
SHTYL_USER = opts.get("shtyl_user") or "user"
SHTYL_PASS = opts.get("shtyl_password") or "password"
BASE_URL = f"http://{SHTYL_IP}:{SHTYL_PORT}"

BASE_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
    "Referer": f"{BASE_URL}/home.stm",
}

def get_session():
    s = requests.Session()
    s.headers.update(BASE_HEADERS)
    if AUTO_LOGIN:
        s.auth = HTTPDigestAuth(SHTYL_USER, SHTYL_PASS)
        return s
    auth = request.authorization
    if auth and auth.username and auth.password:
        s.auth = HTTPDigestAuth(auth.username, auth.password)
    return s

@app.route("/")
def root():
    ingress_prefix = request.headers.get("X-Ingress-Path", "").rstrip("/")
    return redirect(f"{ingress_prefix}/home.stm", code=302)

@app.route("/<path:path>", methods=["GET", "POST"])
def proxy(path):
    ingress_prefix = request.headers.get("X-Ingress-Path", "").rstrip("/")
    target = f"{BASE_URL}/{path}"

    if not AUTO_LOGIN and not request.authorization:
        return Response(
            "Требуется авторизация Штиль ИнСтаб",
            status=401,
            headers={"WWW-Authenticate": 'Basic realm="Shtyl InStab"'},
        )

    session = get_session()

    try:
        if request.method == "POST":
            resp = session.post(target, params=request.args, data=request.get_data(), timeout=10)
        else:
            resp = session.get(target, params=request.args, timeout=10)
    except Exception as e:
        return Response(f"Ошибка подключения к стабилизатору: {e}", status=502)

    if not AUTO_LOGIN and resp.status_code == 401:
        return Response(
            "Неверный логин или пароль Штиль ИнСтаб",
            status=401,
            headers={"WWW-Authenticate": 'Basic realm="Shtyl InStab"'},
        )

    content = resp.content
    if content[:2] == b"\x1f\x8b":
        try:
            content = gzip.decompress(content)
        except Exception:
            pass

    ctype = resp.headers.get("Content-Type", "text/html")
    if any(t in ctype for t in ("text/html", "text/css", "javascript")) or path.endswith((".stm", ".ajx", ".js", ".css")):
        try:
            text = content.decode("utf-8")
        except UnicodeDecodeError:
            text = content.decode("windows-1251", errors="replace")
            text = text.replace("windows-1251", "utf-8").replace("Windows-1251", "utf-8")
        if ingress_prefix:
            for attr in ('href="/', 'src="/', 'action="/', "href='/", "src='/", "action='/"):
                text = text.replace(attr, attr[:-1] + ingress_prefix + "/")
        content = text.encode("utf-8")
        ctype = f"{ctype.split(';')[0]}; charset=utf-8"

    return Response(content, status=resp.status_code, content_type=ctype)

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=8099)
