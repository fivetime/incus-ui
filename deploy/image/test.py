#!/usr/bin/env python3
"""Run the image as it is deployed, next to a stand-in for the socket of Incus.

    sudo deploy/image/test.py <image> [docker|podman]
"""
import base64
import hashlib
import http.client
import http.server
import os
import re
import shutil
import socket
import socketserver
import ssl
import subprocess
import sys
import tempfile
import threading
import time
import urllib.parse

IMAGE = sys.argv[1]
ENGINE = sys.argv[2] if len(sys.argv) > 2 else "docker"
NAME = "incus-ui-test"
PORT = 8444
COCKPIT = 19090
HERE = "127.0.0.1:%d" % PORT
SIZE = 64 << 20


class FakeIncus(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def address_string(self):
        return "unix"

    def log_message(self, *args):
        pass

    def do_GET(self):
        if self.headers.get("Upgrade") == "websocket":
            key = self.headers["Sec-WebSocket-Key"].encode()
            magic = b"258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
            self.send_response(101)
            self.send_header("Upgrade", "websocket")
            self.send_header("Connection", "Upgrade")
            accept = base64.b64encode(hashlib.sha1(key + magic).digest())
            self.send_header("Sec-WebSocket-Accept", accept.decode())
            self.end_headers()
            self.connection.sendall(self.connection.recv(100))
            self.close_connection = True
            return
        self.reply(("incus " + self.path).encode())

    def do_POST(self):
        left = int(self.headers["Content-Length"])
        total = 0
        while left:
            data = self.rfile.read(min(left, 1 << 20))
            total += len(data)
            left -= len(data)
        self.reply(str(total).encode())

    def reply(self, body):
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


PASSWORD = "p\u00e4ss w+rd&=%"


class FakeCockpit(http.server.BaseHTTPRequestHandler):
    tries = 0
    down = False

    def log_message(self, *args):
        pass

    def do_GET(self):
        FakeCockpit.tries += 1
        good = "Basic " + base64.b64encode(("root:" + PASSWORD).encode()).decode()
        ok = self.path == "/cockpit/login" and self.headers["Authorization"] == good
        body = b'{"csrf-token": "x"}' if ok else b"{}"
        self.send_response(500 if self.down else 200 if ok or self.down is None else 401)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


class Server(socketserver.ThreadingMixIn, socketserver.UnixStreamServer):
    daemon_threads = True


def serve(path):
    if os.path.exists(path):
        os.unlink(path)
    server = Server(path, FakeIncus)
    os.chmod(path, 0o660)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


TLS = ssl._create_unverified_context()


def https(path, method="GET", body=None, **headers):
    return request(path, method, body, http.client.HTTPSConnection(
        "127.0.0.2", PORT, timeout=20, context=TLS), **headers)


def request(path, method="GET", body=None, conn=None, **headers):
    conn = conn or http.client.HTTPConnection("127.0.0.1", PORT, timeout=20)
    headers = {k.replace("_", "-"): v for k, v in headers.items()}
    conn.request(method, path, body, headers)
    resp = conn.getresponse()
    return resp.status, resp.read(), resp.headers


failed = 0
if os.geteuid():
    sys.exit("Run it as root: the socket of Incus belongs to root.")


def check(what, good):
    global failed
    failed += not good
    print("ok  " if good else "FAIL", what, flush=True)


def engine(*args, **kw):
    return subprocess.run([ENGINE, *args], text=True, capture_output=True, **kw)


tmp = tempfile.mkdtemp()
os.chmod(tmp, 0o711)
sock = os.path.join(tmp, "unix.socket")
server = serve(sock)
conf = tempfile.mkdtemp()
os.chmod(conf, 0o755)
subprocess.run([
    "openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-subj", "/CN=test",
    "-keyout", conf + "/key", "-out", conf + "/cert"], check=True, capture_output=True)
with open(conf + "/https.conf", "w") as f:
    f.write("""server {
    listen 127.0.0.2:%d ssl;
    ssl_certificate /etc/incus-ui/cert;
    ssl_certificate_key /etc/incus-ui/key;
    set $cockpit https://127.0.0.1:%d;
    include /etc/nginx/https.inc;
}
""" % (PORT, COCKPIT))
cockpit = http.server.ThreadingHTTPServer(("127.0.0.1", COCKPIT), FakeCockpit)
context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
context.load_cert_chain(conf + "/cert", conf + "/key")
cockpit.socket = context.wrap_socket(cockpit.socket, server_side=True)
threading.Thread(target=cockpit.serve_forever, daemon=True).start()
try:
    run = engine(
        "run", "-d", "--name", NAME, "--network=host", "--read-only",
        "--tmpfs=/tmp", "--cap-drop=all", "--cap-add=SETGID",
        "--security-opt=no-new-privileges",
        "-v", tmp + ":/var/lib/incus:ro", "-v", conf + ":/etc/incus-ui:ro", IMAGE)
    if run.returncode:
        sys.exit(run.stderr)
    for _ in range(50):
        try:
            request("/ui/")
            break
        except OSError:
            time.sleep(0.2)

    status, page, headers = request("/ui/")
    check("the page", status == 200 and b"<title>Incus UI</title>" in page)
    check("no frames", headers["X-Frame-Options"] == "DENY")
    assets = re.findall(r"/ui/assets/([\w.-]+\.(?:js|css))", page.decode())
    check("its scripts and styles: %s" % assets, len(assets) >= 2 and all(
        request("/ui/assets/" + a)[0] == 200 for a in assets))
    check("a page address", request("/ui/project/default/instances")[1] == page)
    check("a missing asset", request("/ui/assets/none.js")[0] == 404)
    status, _, headers = request("/")
    check("/ leads to the UI", status == 302 and headers["Location"].endswith("/ui/"))
    check("anything else", request("/internal/x")[0] == 404)

    path = "/1.0/instances?recursion=2&project=a%2Fb"
    check("the API", request(path)[1].decode() == "incus " + path)
    check("a large upload", request("/1.0/images", "POST", bytes(SIZE))[1] == str(SIZE).encode())
    check("a request of the UI itself", request(
        "/1.0", Origin="http://" + HERE, Sec_Fetch_Site="same-origin")[0] == 200)
    check("through a tunnel on another port", request(
        "/1.0", Host="localhost:9999", Origin="http://localhost:9999")[0] == 200)

    for what, headers in {
        "another host name": {"Host": "evil.example:8444"},
        "a host name that starts alike": {"Host": "127.0.0.1.evil.example"},
        "another origin": {"Origin": "https://evil.example"},
        "another port of this machine": {"Origin": "http://127.0.0.1:3000"},
        "a page without an origin": {"Origin": "null"},
        "another site": {"Sec_Fetch_Site": "cross-site"},
        "the same site, not the same origin": {"Sec_Fetch_Site": "same-site"},
    }.items():
        check("refused: " + what, request("/1.0", **headers)[0] == 403)

    for origin, answer in (("http://" + HERE, b"101"), ("https://evil.example", b"403")):
        ws = socket.create_connection(("127.0.0.1", PORT), timeout=10)
        ws.sendall((
            "GET /1.0/events HTTP/1.1\r\nHost: %s\r\nUpgrade: websocket\r\n"
            "Connection: Upgrade\r\nSec-WebSocket-Key: dGVzdA==\r\n"
            "Sec-WebSocket-Version: 13\r\nOrigin: %s\r\n\r\n" % (HERE, origin)).encode())
        head = ws.recv(4096)
        good = head.split()[1] == answer
        if answer == b"101":
            ws.sendall(b"ping")
            good = good and ws.recv(100) == b"ping"
        check("websocket from %s: %s" % (origin, answer.decode()), good)
        ws.close()

    def login(user, password, **headers):
        body = urllib.parse.urlencode({"user": user, "password": password})
        status, page, reply = https("/login/try", "POST", body, **headers)
        if status == 303:
            check("https: a login leads to the UI", reply["Location"].endswith("/ui/"))
        return status, reply["Set-Cookie"] or "", page

    status, page, headers = https("/login")
    check("https: the login page", status == 200 and b"/login/try" in page
          and "default-src 'none'" in headers["Content-Security-Policy"]
          # With no-referrer, browsers send the form with "Origin: null".
          and headers["Referrer-Policy"] == "same-origin")
    for path in ("/ui/", "/ui/login", "/ui/project/default/instances"):
        status, _, headers = https(path)
        check("https: %s leads to it" % path, status == 302 and headers["Location"].endswith("/login"))
    for path in ("/1.0", "/1.0/events", "/os/1.0", "/documentation/", "/ui/assets/" + assets[0]):
        check("https: nothing without a login: " + path, https(path)[0] == 401)
    check("https: internal addresses", https("/auth")[0] == 404)
    for what, cookie in {"made up": "0" * 64, "empty": "", "a name of the store": "sessions"}.items():
        check("https: a session %s" % what, https("/1.0", Cookie="__Host-incus-ui=" + cookie)[0] == 401)
    check("https: a login from another site", login(
        "root", PASSWORD, Origin="https://evil.example")[0] == 403)
    check("https: a login with GET", https("/login/try")[0] == 405)
    FakeCockpit.tries = 0
    check("https: another user", login("simon", PASSWORD)[0] == 401 and not FakeCockpit.tries)
    check("https: a wrong password", login("root", "wrong")[:2] == (401, ""))
    time.sleep(7)
    status, cookie, _ = login("root", PASSWORD, Origin="https://127.0.0.2:%d" % PORT, Sec_Fetch_Site="same-origin")
    check("https: the right password", status == 303 and all(
        a in cookie for a in ("__Host-incus-ui=", "Secure", "HttpOnly", "SameSite=Strict")))
    cookie = "theme=x; " + cookie.split(";")[0]
    check("https: the page", https("/ui/", Cookie=cookie)[1] == request("/ui/")[1])
    check("https: the API", https("/1.0/x", Cookie=cookie)[1] == b"incus /1.0/x")
    check("https: a large upload", https(
        "/1.0/images", "POST", bytes(SIZE), Cookie=cookie)[1] == str(SIZE).encode())
    check("https: refused with a session: another origin", https(
        "/1.0", Cookie=cookie, Origin="https://evil.example")[0] == 403)
    check("https: refused with a session: Cockpit's own port", https(
        "/1.0", Cookie=cookie, Origin="https://127.0.0.2:9090", Sec_Fetch_Site="same-site")[0] == 403)
    for value, answer in ((cookie, b"101"), ("", b"401")):
        ws = TLS.wrap_socket(socket.create_connection(("127.0.0.2", PORT), timeout=10))
        ws.sendall((
            "GET /1.0/events HTTP/1.1\r\nHost: 127.0.0.2:%d\r\nUpgrade: websocket\r\n"
            "Connection: Upgrade\r\nSec-WebSocket-Key: dGVzdA==\r\nCookie: %s\r\n"
            "Sec-WebSocket-Version: 13\r\nOrigin: https://127.0.0.2:%d\r\n\r\n"
            % (PORT, value, PORT)).encode())
        good = ws.recv(4096).split()[1] == answer
        if answer == b"101":
            ws.sendall(b"ping")
            good = good and ws.recv(100) == b"ping"
        check("https: websocket: " + answer.decode(), good)
        ws.close()
    status, _, headers = https("/logout", Cookie=cookie)
    check("https: logout", status == 303 and headers["Location"].endswith("/login")
          and https("/1.0", Cookie=cookie)[0] == 401)
    check("http on the port of https", request(
        "/ui/", conn=http.client.HTTPConnection("127.0.0.2", PORT, timeout=10))[0] == 301)
    FakeCockpit.down = True
    check("https: Cockpit out of order", login("root", PASSWORD)[:2] == (502, ""))
    FakeCockpit.down = None
    check("https: a 200 that is no login", login("root", "wrong")[:2] == (502, ""))
    FakeCockpit.down = False
    check("https: many tries", 429 in [login("root", "wrong")[0] for _ in range(8)])

    with open("/proc/net/tcp") as tcp, open("/proc/net/tcp6") as tcp6:
        listen = sorted(line.split()[1] for line in [*tcp, *tcp6]
                        if line.split()[3] == "0A" and line.split()[1].endswith(":%04X" % PORT))
    check("listens on the given addresses only", listen == [
        "0100007F:%04X" % PORT, "0200007F:%04X" % PORT])

    server.shutdown()
    server.server_close()
    check("Incus stopped", request("/1.0")[0] == 502)
    server = serve(sock)
    check("Incus started again", request("/1.0")[0] == 200)

    begin = time.time()
    engine("stop", "-t", "10", NAME)
    check("stops at once", time.time() - begin < 8)
finally:
    logs = engine("logs", NAME)
    logs = logs.stdout + logs.stderr
    check("no password in the log", PASSWORD not in logs and "wrong" not in logs)
    print(logs[-3000:])
    engine("rm", "-f", NAME)
    shutil.rmtree(tmp)
    shutil.rmtree(conf)
sys.exit(1 if failed else 0)
