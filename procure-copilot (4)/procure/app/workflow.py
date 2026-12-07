"""State machine hồ sơ mua sắm + phân quyền + approval gate + PR idempotent.
draft -> policy_review -> sourcing -> pending_approval -> approved|rejected -> pr_created   (need_info là nhánh bổ sung)."""
import hashlib
import json
import os
import sqlite3

from . import config, db, extract, policy, rag, scorecard
from .errors import Conflict, Forbidden, Invalid, NotFound

TERMINAL = ("pr_created",)


def next_id(conn, table, prefix, width=3):
    n = conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] + 1
    while conn.execute(f"SELECT 1 FROM {table} WHERE id=?", (f"{prefix}-{n:0{width}d}",)).fetchone():
        n += 1
    return f"{prefix}-{n:0{width}d}"


def get_user(conn, uid):
    return db.one(conn, "SELECT id,username,name,role,dept,approval_limit_vnd FROM users WHERE id=?", (uid,))


def can_view(user, req):
    if user["role"] == "buyer" or req["requester_id"] == user["id"]:
        return True
    return user["role"] == "approver" and req["status"] in ("pending_approval", "approved", "rejected", "pr_created")


def require_view(conn, user, request_id):
    req = db.one(conn, "SELECT * FROM requests WHERE id=?", (request_id,))
    if not req:
        raise NotFound("Không tìm thấy hồ sơ")
    if not can_view(user, req):
        db.audit(conn, user["id"], "access.denied", "request", request_id, request_id=request_id)
        conn.commit()
        raise Forbidden("Bạn không có quyền xem hồ sơ này")
    return req


def require_role(user, *roles):
    if user["role"] not in roles:
        raise Forbidden(f"Chức năng dành cho vai trò: {', '.join(roles)}")


def _set_status(conn, req, status, reason, actor):
    db.audit(conn, actor, "request.status", "request", req["id"], before={"status": req["status"]},
             after={"status": status, "reason": reason}, request_id=req["id"])
    conn.execute("UPDATE requests SET status=?, status_reason=?, updated_at=? WHERE id=?",
                 (status, reason, db.now(), req["id"]))


def set_status(conn, request_id, status, reason, actor):
    _set_status(conn, db.one(conn, "SELECT * FROM requests WHERE id=?", (request_id,)), status, reason, actor)


def touch(conn, request_id, actor, reason):
    """Thay đổi vật chất: tăng version, vô hiệu approval đang chờ/đã duyệt, đưa hồ sơ về sourcing."""
    req = db.one(conn, "SELECT * FROM requests WHERE id=?", (request_id,))
    if req["status"] in TERMINAL:
        raise Conflict("Hồ sơ đã tạo PR; không sửa được (huỷ PR nằm ngoài phạm vi MVP)")
    n = conn.execute("UPDATE approvals SET status='invalidated' WHERE request_id=? AND status IN ('pending','approved')",
                     (request_id,)).rowcount
    conn.execute("UPDATE requests SET version=version+1, updated_at=? WHERE id=?", (db.now(), request_id))
    if n or req["status"] in ("pending_approval", "approved", "rejected"):
        _set_status(conn, req, "sourcing", f"Approval cũ mất hiệu lực vì thay đổi: {reason}", actor)
    return n


# ------------------------------------------------------------------ requests
def create_request(conn, user, d):
    title = (d.get("title") or "").strip()
    cat = d.get("category")
    try:
        qty, budget, mdd = int(d.get("quantity")), int(d.get("budget_vnd")), int(d.get("max_delivery_days"))
    except (TypeError, ValueError):
        raise Invalid("quantity, budget_vnd, max_delivery_days phải là số nguyên")
    if not title or len(title) > 200:
        raise Invalid("Thiếu hoặc quá dài tiêu đề")
    if cat not in config.CATEGORIES:
        raise Invalid(f"Nhóm hàng không hợp lệ: {cat}")
    if qty <= 0 or budget <= 0 or mdd <= 0:
        raise Invalid("Số lượng, ngân sách, thời hạn giao phải > 0")
    rid = next_id(conn, "requests", "REQ")
    conn.execute("INSERT INTO requests(id,requester_id,title,category,quantity,budget_vnd,max_delivery_days,status,version,created_at,updated_at)"
                 " VALUES(?,?,?,?,?,?,?,'draft',1,?,?)", (rid, user["id"], title, cat, qty, budget, mdd, db.now(), db.now()))
    db.audit(conn, user["id"], "request.created", "request", rid, after={"title": title, "budget_vnd": budget}, request_id=rid)
    conn.commit()
    return rid


def update_request(conn, user, request_id, fields):
    """Người yêu cầu bổ sung/sửa hồ sơ của CHÍNH MÌNH khi đang nháp hoặc cần bổ sung. Có audit, tăng version."""
    req = require_view(conn, user, request_id)
    if req["requester_id"] != user["id"]:
        raise Forbidden("Chỉ người yêu cầu được sửa hồ sơ của mình")
    if req["status"] not in ("draft", "need_info"):
        raise Conflict("Chỉ sửa được khi hồ sơ đang nháp hoặc cần bổ sung")
    allowed = {"budget_vnd", "quantity", "max_delivery_days"}
    if not isinstance(fields, dict) or not fields or set(fields) - allowed:
        raise Invalid(f"Chỉ được sửa: {sorted(allowed)}")
    new = {}
    for k, v in fields.items():
        try:
            n = int(v)
        except (TypeError, ValueError):
            raise Invalid(f"{k} phải là số nguyên")
        if n <= 0:
            raise Invalid(f"{k} phải > 0")
        new[k] = n
    sets = ", ".join(f"{k}=?" for k in new)
    conn.execute(f"UPDATE requests SET {sets}, updated_at=? WHERE id=?", (*new.values(), db.now(), request_id))
    db.audit(conn, user["id"], "request.updated", "request", request_id,
             before={k: req[k] for k in new}, after=new, request_id=request_id)
    touch(conn, request_id, user["id"], "người yêu cầu cập nhật hồ sơ")
    conn.commit()
    return {k: new[k] for k in new}


def add_quote(conn, user, request_id, vendor_id, filename=None, content=None, raw_text=None, structured=None, embedder=None):
    require_role(user, "buyer")
    req = require_view(conn, user, request_id)
    if req["status"] in TERMINAL:
        raise Conflict("Hồ sơ đã tạo PR")
    if not db.one(conn, "SELECT 1 x FROM vendors WHERE id=?", (vendor_id,)):
        raise Invalid("Nhà cung cấp không tồn tại")
    stype, text = "text", raw_text
    if content is not None:
        try:
            src = extract.read_source(filename, content)
        except extract.SourceError as e:
            db.audit(conn, user["id"], "quote.source_rejected", "request", request_id, after={"file": filename, "error": str(e)},
                     request_id=request_id)
            conn.commit()
            raise Invalid(f"Không đọc được file báo giá: {e}", code="source_error")
        stype, text, structured = src["type"], src["text"], src["structured"]
    if not text or not text.strip():
        raise Invalid("Thiếu nội dung báo giá")
    qid = next_id(conn, "quotes", "Q")
    safe = os.path.basename(filename) if filename else None
    conn.execute("INSERT INTO quotes(id,request_id,vendor_id,status,source_type,source_file,raw_text,created_by,created_at,updated_at)"
                 " VALUES(?,?,?,'raw',?,?,?,?,?,?)", (qid, request_id, vendor_id, stype, safe, text, user["id"], db.now(), db.now()))
    db.audit(conn, user["id"], "quote.added", "quote", qid, after={"vendor": vendor_id, "type": stype}, request_id=request_id)
    if structured is not None:
        from . import schemas
        clean, errors = schemas.validate_quote(structured)
        if errors:
            conn.execute("UPDATE quotes SET status='extraction_failed', flags_json=? WHERE id=?",
                         (db.jdump({"extraction_error": "; ".join(errors)}), qid))
        else:
            extract.finalize_quote(conn, qid, clean, text, user["id"], source_type=stype)
    rag.index_quote(conn, qid, embedder)
    touch(conn, request_id, user["id"], f"thêm báo giá {qid}")
    conn.commit()
    return qid


def update_quote(conn, user, quote_id, fields):
    """Buyer bổ sung/sửa trường báo giá (vd. điều khoản còn thiếu). Mọi sửa đổi được audit và vô hiệu approval cũ."""
    require_role(user, "buyer")
    q = db.one(conn, "SELECT * FROM quotes WHERE id=?", (quote_id,))
    if not q:
        raise NotFound("Không tìm thấy báo giá")
    require_view(conn, user, q["request_id"])
    from . import schemas
    cur = json.loads(q["data_json"]) if q["data_json"] else {}
    allowed = set(schemas.REQUIRED) | set(schemas.OPTIONAL)
    unknown = set(fields) - allowed
    if unknown:
        raise Invalid(f"Trường không được phép sửa: {sorted(unknown)}")
    merged = {**{k: v for k, v in cur.items() if k != "total_vnd"}, **fields}
    clean, errors = schemas.validate_quote(merged)
    if errors:
        raise Invalid("; ".join(errors))
    before = {k: cur.get(k) for k in fields}
    flags = json.loads(q["flags_json"]) if q["flags_json"] else {}
    flags.pop("ungrounded", None)           # người dùng đã xác nhận trực tiếp
    extract.finalize_quote(conn, quote_id, clean, q["raw_text"] or "", user["id"], flags)
    db.audit(conn, user["id"], "quote.updated", "quote", quote_id, before=before, after={k: clean.get(k) for k in fields},
             request_id=q["request_id"])
    touch(conn, q["request_id"], user["id"], f"sửa báo giá {quote_id}")
    conn.commit()
    return db.one(conn, "SELECT id,status,missing_json FROM quotes WHERE id=?", (quote_id,))


# ------------------------------------------------------------------ payload / approval
def current_payload(conn, req):
    q = db.one(conn, "SELECT * FROM quotes WHERE id=?", (req["selected_quote_id"],)) if req["selected_quote_id"] else None
    d = json.loads(q["data_json"]) if q and q["data_json"] else {}
    return {"request_id": req["id"], "request_version": req["version"], "budget_vnd": req["budget_vnd"], "quantity": req["quantity"],
            "quote_id": q["id"] if q else None, "quote_version": q["version"] if q else None, "vendor_id": q["vendor_id"] if q else None,
            "total_vnd": d.get("total_vnd"), "delivery_days": d.get("delivery_days"), "warranty_months": d.get("warranty_months")}


def payload_hash(p):
    return hashlib.sha256(db.jdump(p).encode()).hexdigest()


def select_vendor(conn, user, request_id, quote_id, override_note=None):
    require_role(user, "buyer")
    req = require_view(conn, user, request_id)
    if req["status"] in TERMINAL:
        raise Conflict("Hồ sơ đã tạo PR")
    if req["status"] in ("draft", "need_info", "policy_review"):
        raise Conflict("Hãy chạy AI agent để phân tích và so sánh báo giá trước khi chọn vendor")
    sc = scorecard.latest(conn, request_id)
    if not sc or not sc["fresh"]:
        raise Conflict("Scorecard chưa có hoặc đã cũ — chạy lại agent")
    chk = policy.check_policy_budget(conn, request_id)
    if quote_id not in chk["eligible_quote_ids"]:
        why = chk["blocked"].get(quote_id) or chk["needs_info"].get(quote_id) or ["không thuộc hồ sơ"]
        raise Conflict(f"Báo giá {quote_id} không đủ điều kiện chọn: {', '.join(why)}")
    if chk["request_rules"][0]["status"] != "pass":
        raise Conflict(chk["request_rules"][0]["detail"])
    top = sc["rows"][0]["quote_id"] if sc["rows"] else None
    if quote_id != top and len((override_note or "").strip()) < 10:
        raise Invalid(f"Báo giá {quote_id} không phải hạng 1 ({top}); cần ghi lý do chọn khác (≥10 ký tự)", code="override_required")
    if req["selected_quote_id"] != quote_id or req["status"] != "sourcing":
        touch(conn, request_id, user["id"], f"chọn vendor {quote_id}")
    conn.execute("UPDATE requests SET selected_quote_id=?, override_note=?, updated_at=? WHERE id=?",
                 (quote_id, (override_note or None) if quote_id != top else None, db.now(), request_id))
    db.audit(conn, user["id"], "vendor.selected", "request", request_id,
             after={"quote_id": quote_id, "rank1": top, "override_note": override_note if quote_id != top else None}, request_id=request_id)
    conn.commit()


def submit_for_approval(conn, user, request_id):
    require_role(user, "buyer")
    req = require_view(conn, user, request_id)
    if req["status"] != "sourcing" or not req["selected_quote_id"]:
        raise Conflict("Cần ở trạng thái sourcing và đã chọn vendor")
    sc = scorecard.latest(conn, request_id)
    chk = policy.check_policy_budget(conn, request_id)
    if not sc or not sc["fresh"] or req["selected_quote_id"] not in chk["eligible_quote_ids"] or chk["request_rules"][0]["status"] != "pass":
        raise Conflict("Dữ liệu đã thay đổi hoặc không còn đạt policy — chạy lại agent và chọn lại vendor")
    conn.execute("UPDATE approvals SET status='invalidated' WHERE request_id=? AND status='pending'", (request_id,))
    conn.execute("UPDATE requests SET submitted_by=? WHERE id=?", (user["id"], request_id))
    req = db.one(conn, "SELECT * FROM requests WHERE id=?", (request_id,))
    p = current_payload(conn, req)
    aid = next_id(conn, "approvals", "AP")
    conn.execute("INSERT INTO approvals(id,request_id,quote_id,payload_json,payload_hash,status,submitted_by,created_at)"
                 " VALUES(?,?,?,?,?,'pending',?,?)", (aid, request_id, req["selected_quote_id"], db.jdump(p), payload_hash(p), user["id"], db.now()))
    _set_status(conn, req, "pending_approval", "Chờ người có thẩm quyền phê duyệt", user["id"])
    db.audit(conn, user["id"], "approval.submitted", "approval", aid, after=p, request_id=request_id)
    conn.commit()
    return aid


def decide(conn, user, request_id, decision, comment=None, auto_pr=True):
    require_role(user, "approver")
    req = require_view(conn, user, request_id)
    if decision not in ("approved", "rejected"):
        raise Invalid("decision phải là approved hoặc rejected")
    ap = db.one(conn, "SELECT * FROM approvals WHERE request_id=? AND status='pending' ORDER BY created_at DESC, id DESC LIMIT 1", (request_id,))
    if req["status"] != "pending_approval" or not ap:
        raise Conflict("Hồ sơ không ở trạng thái chờ duyệt (hoặc approval đã bị vô hiệu)")
    if decision == "rejected" and len((comment or "").strip()) < 5:
        raise Invalid("Từ chối cần nêu lý do")
    full = db.one(conn, "SELECT * FROM users WHERE id=?", (user["id"],))
    live = current_payload(conn, req)
    if payload_hash(live) != ap["payload_hash"]:
        conn.execute("UPDATE approvals SET status='invalidated' WHERE id=?", (ap["id"],))
        _set_status(conn, req, "sourcing", "Payload thay đổi sau khi trình duyệt", user["id"])
        conn.commit()
        raise Conflict("Payload đã thay đổi sau khi trình duyệt; approval bị vô hiệu, cần trình lại")
    rules = policy.evaluate_approval(req, live["total_vnd"], full, policy.load_policies(conn))
    fails = [r for r in rules if r["status"] != "pass"]
    if decision == "approved" and fails:
        db.audit(conn, user["id"], "approval.blocked", "approval", ap["id"], after={"rules": fails}, request_id=request_id)
        conn.commit()
        raise Forbidden("; ".join(f"{r['rule_id']}: {r['detail']}" for r in fails), code="policy_blocked")
    if decision == "rejected" and any(r["rule_id"] == "POL-06" and r["status"] == "fail" for r in rules):
        raise Forbidden("POL-06: không được tự xử lý hồ sơ của mình", code="policy_blocked")
    conn.execute("UPDATE approvals SET status=?, decided_by=?, decided_at=?, comment=? WHERE id=?",
                 (decision, user["id"], db.now(), comment, ap["id"]))
    db.audit(conn, user["id"], f"approval.{decision}", "approval", ap["id"], after={"comment": comment, "payload_hash": ap["payload_hash"]},
             request_id=request_id)
    _set_status(conn, req, decision, comment or "", user["id"])
    conn.commit()
    pr = None
    if decision == "approved" and auto_pr:
        pr = create_pr(conn, user, request_id, ap["id"])
    return {"approval_id": ap["id"], "decision": decision, "pr": pr}


def create_pr(conn, user, request_id, approval_id):
    """Chỉ tạo PR mô phỏng khi approval còn hiệu lực. Idempotent theo approval_id."""
    require_role(user, "buyer", "approver")
    req = require_view(conn, user, request_id)
    ap = db.one(conn, "SELECT * FROM approvals WHERE id=? AND request_id=?", (approval_id, request_id))
    key = f"pr:{approval_id}"
    existing = db.one(conn, "SELECT * FROM purchase_requisitions WHERE idempotency_key=?", (key,))
    if existing:
        return {**existing, "duplicate": True}
    if not ap or ap["status"] != "approved":
        raise Conflict("Không có approval hợp lệ để tạo PR")
    live = current_payload(conn, req)
    if req["status"] != "approved" or payload_hash(live) != ap["payload_hash"]:
        raise Conflict("Approval không còn hiệu lực với dữ liệu hiện tại")
    pid = next_id(conn, "purchase_requisitions", "PR", 4)
    try:
        conn.execute("INSERT INTO purchase_requisitions(id,request_id,approval_id,vendor_id,quote_id,total_vnd,idempotency_key,created_at)"
                     " VALUES(?,?,?,?,?,?,?,?)", (pid, request_id, approval_id, live["vendor_id"], live["quote_id"], live["total_vnd"], key, db.now()))
    except sqlite3.IntegrityError:
        conn.rollback()
        return {**db.one(conn, "SELECT * FROM purchase_requisitions WHERE idempotency_key=?", (key,)), "duplicate": True}
    _set_status(conn, req, "pr_created", f"Đã tạo {pid}", user["id"])
    db.audit(conn, user["id"], "pr.created", "pr", pid, after={"approval_id": approval_id, "total_vnd": live["total_vnd"]}, request_id=request_id)
    conn.commit()
    return {**db.one(conn, "SELECT * FROM purchase_requisitions WHERE id=?", (pid,)), "duplicate": False}


# ------------------------------------------------------------------ đọc dữ liệu
def list_requests(conn, user):
    rows = db.many(conn, "SELECT r.*, u.name AS requester_name FROM requests r JOIN users u ON u.id=r.requester_id ORDER BY r.id")
    return [{k: r[k] for k in ("id", "title", "category", "status", "budget_vnd", "requester_id", "requester_name", "updated_at")}
            for r in rows if can_view(user, r)]


def request_detail(conn, user, request_id):
    req = require_view(conn, user, request_id)
    vend = {v["id"]: v for v in db.many(conn, "SELECT * FROM vendors")}
    quotes = []
    for r in db.many(conn, "SELECT * FROM quotes WHERE request_id=? ORDER BY id", (request_id,)):
        q = policy.load_quote(r)
        v = vend[q["vendor_id"]]
        quotes.append({"id": q["id"], "vendor_id": v["id"], "vendor_name": v["name"], "vendor_status": v["status"],
                       "risk_score": v["risk_score"], "status": q["status"], "source_type": q["source_type"],
                       "source_file": q["source_file"], "data": q["data"], "missing": q["missing"], "flags": q["flags"]})
    chk = policy.check_policy_budget(conn, request_id)
    aps = db.many(conn, "SELECT * FROM approvals WHERE request_id=? ORDER BY created_at, id", (request_id,))
    pr = db.one(conn, "SELECT * FROM purchase_requisitions WHERE request_id=?", (request_id,))
    pending = next((a for a in aps if a["status"] == "pending"), None)
    role = user["role"]
    actions = {
        "run_agent": role == "buyer" and req["status"] in ("draft", "need_info", "sourcing", "policy_review"),
        "add_quote": role == "buyer" and req["status"] not in TERMINAL,
        "select": role == "buyer" and req["status"] in ("sourcing", "pending_approval", "approved", "rejected"),
        "submit": role == "buyer" and req["status"] == "sourcing" and bool(req["selected_quote_id"]),
        "decide": role == "approver" and req["status"] == "pending_approval" and pending is not None,
        "create_pr": role in ("buyer", "approver") and req["status"] == "approved",
    }
    rec = json.loads(req["recommendation_json"]) if req["recommendation_json"] else None
    return {"request": {k: v for k, v in req.items() if k != "recommendation_json"}, "quotes": quotes, "policy": chk,
            "scorecard": scorecard.latest(conn, request_id), "recommendation": rec,
            "approvals": [{k: a[k] for k in ("id", "quote_id", "status", "submitted_by", "decided_by", "decided_at", "comment", "created_at")} for a in aps],
            "pr": pr, "actions": actions, "category_label": config.CATEGORIES.get(req["category"])}


def audit_trail(conn, user, request_id):
    require_view(conn, user, request_id)
    return db.many(conn, "SELECT ts,actor,action,entity,entity_id,before_json,after_json FROM audit_log WHERE request_id=? ORDER BY id", (request_id,))


def traces(conn, user, request_id):
    require_role(user, "buyer", "approver")
    require_view(conn, user, request_id)
    return db.many(conn, "SELECT run_id,step,tool,args_json,result_json,ok,error,tokens,latency_ms,llm_mode,ts FROM agent_traces"
                         " WHERE request_id=? ORDER BY id", (request_id,))
