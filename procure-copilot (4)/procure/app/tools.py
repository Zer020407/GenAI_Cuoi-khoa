"""Tool registry: mỗi tool validate tham số + kiểm tra quyền Ở TOOL (không chỉ ở UI)."""
from . import db, extract, policy, rag, scorecard, workflow
from .errors import Forbidden, Invalid, NotFound


class ToolError(Exception):
    pass


TOOLS = {}


def tool(name, params, roles):
    def deco(fn):
        TOOLS[name] = {"fn": fn, "params": params, "roles": roles, "name": name, "doc": (fn.__doc__ or "").strip()}
        return fn
    return deco


def _check_args(spec, args):
    if not isinstance(args, dict):
        raise Invalid("args phải là object")
    extra = set(args) - set(spec["params"])
    if extra:
        raise Invalid(f"Tham số lạ: {sorted(extra)}")
    for k, (typ, required) in spec["params"].items():
        if k not in args or args[k] is None:
            if required:
                raise Invalid(f"Thiếu tham số {k}")
            continue
        if not isinstance(args[k], typ):
            raise Invalid(f"Tham số {k} sai kiểu")
        if isinstance(args[k], str) and len(args[k]) > 300:
            raise Invalid(f"Tham số {k} quá dài")


def call_tool(conn, user, name, args, ctx=None):
    spec = TOOLS.get(name)
    if not spec:
        raise ToolError(f"Tool không tồn tại: {name}")
    if user["role"] not in spec["roles"]:
        raise Forbidden(f"Vai trò {user['role']} không được gọi tool {name}")
    _check_args(spec, args)
    return spec["fn"](conn, user, ctx or {}, **args)


def _vnd(n):
    return f"{int(n):,}".replace(",", ".") + " VND"


@tool("get_request", {"request_id": (str, True)}, ("buyer", "approver", "requester"))
def get_request(conn, user, ctx, request_id):
    """Đọc yêu cầu mua sắm."""
    r = workflow.require_view(conn, user, request_id)
    return {k: r[k] for k in ("id", "title", "category", "quantity", "budget_vnd", "max_delivery_days", "status")}


@tool("lookup_quote_vendor", {"request_id": (str, True)}, ("buyer", "approver"))
def lookup_quote_vendor(conn, user, ctx, request_id):
    """Lấy báo giá + thông tin vendor của đúng hồ sơ."""
    workflow.require_view(conn, user, request_id)
    vend = {v["id"]: v for v in db.many(conn, "SELECT * FROM vendors")}
    out = []
    for r in db.many(conn, "SELECT * FROM quotes WHERE request_id=? ORDER BY id", (request_id,)):
        q = policy.load_quote(r)
        v = vend[q["vendor_id"]]
        out.append({"quote_id": q["id"], "vendor_id": v["id"], "vendor_name": v["name"], "vendor_status": v["status"],
                    "risk_score": v["risk_score"], "status": q["status"], "missing": q["missing"], "flags": list(q["flags"])})
    return {"quotes": out}


@tool("extract_quote", {"quote_id": (str, True)}, ("buyer",))
def extract_quote(conn, user, ctx, quote_id):
    """LLM trích xuất báo giá theo schema, validate, kiểm chứng căn cứ."""
    q = db.one(conn, "SELECT request_id FROM quotes WHERE id=?", (quote_id,))
    if not q:
        raise NotFound("Không tìm thấy báo giá")
    workflow.require_view(conn, user, q["request_id"])
    res = extract.extract_quote(conn, ctx["llm"], quote_id, actor=user["id"], embedder=ctx.get("embedder"))
    conn.commit()
    return res


@tool("check_policy_budget", {"request_id": (str, True), "quote_id": (str, False)}, ("buyer", "approver"))
def check_policy_budget(conn, user, ctx, request_id, quote_id=None):
    """Rule engine backend: ngân sách, số báo giá, vendor, hiệu lực, giao hàng, bảo hành."""
    workflow.require_view(conn, user, request_id)
    return policy.check_policy_budget(conn, request_id, quote_id)


@tool("compute_scorecard", {"request_id": (str, True)}, ("buyer",))
def compute_scorecard(conn, user, ctx, request_id):
    """Tính scorecard (backend) cho các báo giá đủ điều kiện và lưu lại."""
    workflow.require_view(conn, user, request_id)
    chk = policy.check_policy_budget(conn, request_id)
    vend = {v["id"]: v for v in db.many(conn, "SELECT * FROM vendors")}
    items = []
    for qid in chk["eligible_quote_ids"]:
        q = policy.load_quote(db.one(conn, "SELECT * FROM quotes WHERE id=?", (qid,)))
        d, v = q["data"], vend[q["vendor_id"]]
        items.append({"quote_id": qid, "vendor_id": v["id"], "vendor_name": v["name"], "total_vnd": d["total_vnd"],
                      "delivery_days": d["delivery_days"], "warranty_months": d["warranty_months"],
                      "payment_terms_days": d["payment_terms_days"], "risk_score": v["risk_score"]})
    res = scorecard.compute(items)
    res["excluded"] = [{"quote_id": k, "rules": v} for k, v in chk["blocked"].items()]
    conn.execute("INSERT INTO scorecards(request_id,inputs_hash,result_json,created_at) VALUES(?,?,?,?)",
                 (request_id, scorecard.inputs_hash(conn, request_id), db.jdump(res), db.now()))
    db.audit(conn, user["id"], "scorecard.computed", "request", request_id,
             after={"ranking": [(r["quote_id"], r["total_score"]) for r in res["rows"]]}, request_id=request_id)
    conn.commit()
    return res


@tool("search_quote_clauses", {"request_id": (str, True), "query": (str, True)}, ("buyer", "approver"))
def search_quote_clauses(conn, user, ctx, request_id, query):
    """RAG: tìm điều khoản trong báo giá của ĐÚNG hồ sơ + tài liệu policy chung."""
    workflow.require_view(conn, user, request_id)
    return {"hits": rag.search(conn, request_id, query, k=4, embedder=ctx.get("embedder"))}


@tool("create_pr_draft", {"request_id": (str, True), "approval_id": (str, True)}, ("buyer", "approver"))
def create_pr_draft(conn, user, ctx, request_id, approval_id):
    """Tạo PR mô phỏng; chỉ khi approval hợp lệ; idempotent."""
    return workflow.create_pr(conn, user, request_id, approval_id)
