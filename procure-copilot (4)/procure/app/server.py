"""HTTP API + web UI (Python thuần: http.server). Danh tính/role LUÔN lấy từ token -> DB, không đọc từ body/header client.
Chạy: python -m app.server --port 8000"""
import argparse
import base64
import binascii
import json
import re
import sys
import threading
import time
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

from . import agent, config, db, llm as llmmod, security, seed, tools, workflow
from .errors import AppError, AuthError, Forbidden, Invalid, NotFound, RateLimited

STATIC = config.ROOT / "static"
ROUTES = []
_RATE, _RATE_LOCK = {}, threading.Lock()
LLM_FACTORY = llmmod.get_llm          # test có thể thay bằng MockLLM
_LLM = {}


def route(method, pattern):
    def deco(fn):
        ROUTES.append((method, re.compile("^" + pattern + "$"), fn))
        return fn
    return deco


def rate_limit(key, limit, window=60):
    now = time.time()
    with _RATE_LOCK:
        hits = [t for t in _RATE.get(key, []) if now - t < window]
        if len(hits) >= limit:
            raise RateLimited(f"Quá {limit} yêu cầu/{window}s, thử lại sau")
        hits.append(now)
        _RATE[key] = hits


def get_llm():
    if "x" not in _LLM:
        _LLM["x"] = LLM_FACTORY()
    return _LLM["x"]


class Ctx:
    def __init__(self, conn, user, body, params, query, ip):
        self.conn, self.user, self.body, self.params, self.query, self.ip = conn, user, body, params, query, ip


def need_str(body, key):
    v = body.get(key)
    if not isinstance(v, str) or not v.strip():
        raise Invalid(f"Thiếu trường {key}")
    return v.strip()


# --------------------------------------------------------------- public
@route("GET", r"/api/config")
def r_config(c):
    try:
        mode = get_llm().mode
        provider = getattr(get_llm(), "model", "mock")
    except llmmod.LLMError as e:
        mode, provider = "unavailable", str(e)
    return 200, {"llm_mode": mode, "llm_model": provider, "ref_date": config.ref_date(), "fx": config.FX,
                 "fx_ref_date": config.FX_REF_DATE, "categories": config.CATEGORIES}


@route("POST", r"/api/login")
def r_login(c):
    rate_limit(("login", c.ip), 10)
    u = db.one(c.conn, "SELECT * FROM users WHERE username=?", (need_str(c.body, "username"),))
    if not u or not security.verify_password(str(c.body.get("password", "")), u["pw_hash"]):
        db.audit(c.conn, "anonymous", "login.failed", "user", str(c.body.get("username"))[:50])
        c.conn.commit()
        raise AuthError("Sai tên đăng nhập hoặc mật khẩu")
    return 200, {"token": security.make_token(u["id"]), "user": workflow.get_user(c.conn, u["id"])}


# --------------------------------------------------------------- authenticated
@route("GET", r"/api/me")
def r_me(c):
    return 200, c.user


@route("GET", r"/api/vendors")
def r_vendors(c):
    return 200, [{**v, "categories": json.loads(v["categories"])} for v in db.many(c.conn, "SELECT * FROM vendors ORDER BY id")]


@route("GET", r"/api/requests")
def r_list(c):
    return 200, workflow.list_requests(c.conn, c.user)


@route("POST", r"/api/requests")
def r_create(c):
    return 201, {"id": workflow.create_request(c.conn, c.user, c.body)}


@route("GET", r"/api/requests/(?P<rid>[\w-]+)")
def r_detail(c):
    return 200, workflow.request_detail(c.conn, c.user, c.params["rid"])


@route("PATCH", r"/api/requests/(?P<rid>[\w-]+)")
def r_update_request(c):
    return 200, workflow.update_request(c.conn, c.user, c.params["rid"], c.body.get("fields"))


@route("POST", r"/api/requests/(?P<rid>[\w-]+)/quotes")
def r_add_quote(c):
    rate_limit(("quote", c.user["id"]), 30)
    content = None
    if c.body.get("content_b64"):
        try:
            content = base64.b64decode(c.body["content_b64"], validate=True)
        except (binascii.Error, ValueError):
            raise Invalid("content_b64 không hợp lệ")
    qid = workflow.add_quote(c.conn, c.user, c.params["rid"], need_str(c.body, "vendor_id"), filename=c.body.get("filename"),
                             content=content, raw_text=c.body.get("raw_text"))
    return 201, {"id": qid}


@route("PATCH", r"/api/quotes/(?P<qid>[\w-]+)")
def r_patch_quote(c):
    fields = c.body.get("fields")
    if not isinstance(fields, dict) or not fields:
        raise Invalid("Thiếu fields")
    return 200, workflow.update_quote(c.conn, c.user, c.params["qid"], fields)


@route("POST", r"/api/requests/(?P<rid>[\w-]+)/agent/run")
def r_agent(c):
    rate_limit(("agent", c.user["id"]), 10)
    try:
        llm = get_llm()
    except llmmod.LLMUnavailable as e:
        raise AppError(str(e), code="llm_unavailable")
    return 200, agent.run_agent(c.conn, c.user, c.params["rid"], llm)


@route("POST", r"/api/requests/(?P<rid>[\w-]+)/select")
def r_select(c):
    workflow.select_vendor(c.conn, c.user, c.params["rid"], need_str(c.body, "quote_id"), c.body.get("override_note"))
    return 200, {"ok": True}


@route("POST", r"/api/requests/(?P<rid>[\w-]+)/submit")
def r_submit(c):
    return 200, {"approval_id": workflow.submit_for_approval(c.conn, c.user, c.params["rid"])}


@route("POST", r"/api/requests/(?P<rid>[\w-]+)/decision")
def r_decide(c):
    # Chủ ý bỏ qua mọi 'role'/'user_id' do client gửi: danh tính lấy từ token.
    return 200, workflow.decide(c.conn, c.user, c.params["rid"], need_str(c.body, "decision"), c.body.get("comment"))


@route("POST", r"/api/requests/(?P<rid>[\w-]+)/create-pr")
def r_pr(c):
    return 200, tools.call_tool(c.conn, c.user, "create_pr_draft", {"request_id": c.params["rid"], "approval_id": need_str(c.body, "approval_id")})


@route("GET", r"/api/requests/(?P<rid>[\w-]+)/audit")
def r_audit(c):
    return 200, workflow.audit_trail(c.conn, c.user, c.params["rid"])


@route("GET", r"/api/requests/(?P<rid>[\w-]+)/traces")
def r_traces(c):
    return 200, workflow.traces(c.conn, c.user, c.params["rid"])


@route("GET", r"/api/requests/(?P<rid>[\w-]+)/search")
def r_search(c):
    q = (c.query.get("q") or [""])[0]
    if not q.strip():
        raise Invalid("Thiếu q")
    return 200, tools.call_tool(c.conn, c.user, "search_quote_clauses", {"request_id": c.params["rid"], "query": q[:200]}, {})


PUBLIC = {"/api/config", "/api/login"}


class Handler(BaseHTTPRequestHandler):
    server_version = "ProcureAgent/1.0"

    def log_message(self, fmt, *a):
        if "--quiet" not in sys.argv:
            sys.stderr.write("%s %s\n" % (self.address_string(), fmt % a))

    def _send(self, status, obj, ctype="application/json; charset=utf-8"):
        data = obj if isinstance(obj, bytes) else json.dumps(obj, ensure_ascii=False, default=str).encode()
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def _static(self, path):
        rel = "index.html" if path in ("/", "") else path.lstrip("/")
        f = (STATIC / rel).resolve()
        if STATIC.resolve() not in f.parents and f != STATIC.resolve() or not f.is_file():
            return self._send(404, {"error": "Không tìm thấy", "code": "not_found"})
        ctype = {"html": "text/html", "js": "text/javascript", "css": "text/css"}.get(f.suffix[1:], "application/octet-stream")
        self._send(200, f.read_bytes(), ctype + "; charset=utf-8")

    def _handle(self, method):
        u = urlparse(self.path)
        if not u.path.startswith("/api/"):
            return self._static(u.path) if method == "GET" else self._send(405, {"error": "Method not allowed"})
        conn = None
        try:
            n = int(self.headers.get("Content-Length") or 0)
            if n > 8 * 1024 * 1024:
                raise Invalid("Nội dung quá lớn")
            body = {}
            if n:
                try:
                    body = json.loads(self.rfile.read(n).decode("utf-8"))
                except (ValueError, UnicodeDecodeError):
                    raise Invalid("Body không phải JSON hợp lệ")
                if not isinstance(body, dict):
                    raise Invalid("Body phải là object JSON")
            for m, rx, fn in ROUTES:
                mt = rx.match(u.path)
                if m == method and mt:
                    conn = db.connect()
                    user = None
                    if u.path not in PUBLIC:
                        tok = (self.headers.get("Authorization") or "")[7:]
                        uid = security.parse_token(tok) if tok else None
                        user = workflow.get_user(conn, uid) if uid else None
                        if not user:
                            raise AuthError("Cần đăng nhập")
                    ctx = Ctx(conn, user, body, mt.groupdict(), parse_qs(u.query), self.client_address[0])
                    status, out = fn(ctx)
                    return self._send(status, out)
            raise NotFound("Không có API này")
        except AppError as e:
            self._send(e.status, {"error": e.message, "code": e.code, **e.extra})
        except Exception:
            traceback.print_exc()
            self._send(500, {"error": "Lỗi hệ thống", "code": "internal"})
        finally:
            if conn:
                conn.close()

    def do_GET(self): self._handle("GET")
    def do_POST(self): self._handle("POST")
    def do_PATCH(self): self._handle("PATCH")


def make_server(host="127.0.0.1", port=8000):
    config.DATA_DIR.mkdir(parents=True, exist_ok=True)
    conn = db.connect()
    db.init_db(conn)
    seed.seed(conn)
    conn.close()
    return ThreadingHTTPServer((host, port), Handler)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8000)
    ap.add_argument("--quiet", action="store_true")
    a = ap.parse_args()
    srv = make_server(a.host, a.port)
    mode = "mock (CHỈ ĐỂ TEST)" if config.env("LLM_PROVIDER", "openai") == "mock" else config.env("LLM_PROVIDER", "openai")
    print(f"Procurement Copilot chạy tại http://{a.host}:{a.port}  | LLM: {mode}")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\nDừng.")


if __name__ == "__main__":
    main()
