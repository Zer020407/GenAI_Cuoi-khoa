"""Rule engine policy/ngân sách (deterministic, chạy ở backend). Mọi kết quả trả rule_id + dữ liệu đã dùng.
Trạng thái: pass | fail | warn | needs_info."""
import json

from . import config, db


def R(rule, status, detail, data=None):
    return {"rule_id": rule, "status": status, "detail": detail, "data": data or {}}


def load_policies(conn):
    return {r["rule_id"]: {**r, "params": json.loads(r["params_json"] or "{}")}
            for r in db.many(conn, "SELECT * FROM policies")}


def load_quote(row):
    q = dict(row)
    q["data"] = json.loads(q["data_json"]) if q.get("data_json") else {}
    q["missing"] = json.loads(q["missing_json"]) if q.get("missing_json") else []
    q["flags"] = json.loads(q["flags_json"]) if q.get("flags_json") else {}
    return q


def evaluate_quote(req, q, vendor, pol, today):
    d, out = q["data"], []
    total = d.get("total_vnd")
    if total is None:
        out.append(R("POL-01", "needs_info", "Chưa đủ dữ liệu để tính tổng chi phí", {"missing": q["missing"]}))
    elif total > req["budget_vnd"]:
        out.append(R("POL-01", "fail", f"Tổng {total:,} VND vượt ngân sách {req['budget_vnd']:,} VND".replace(",", "."),
                     {"total_vnd": total, "budget_vnd": req["budget_vnd"]}))
    else:
        out.append(R("POL-01", "pass", "Trong ngân sách", {"total_vnd": total, "budget_vnd": req["budget_vnd"]}))
    cats = json.loads(vendor["categories"])
    if vendor["status"] != "active":
        out.append(R("POL-03", "fail", f"Nhà cung cấp {vendor['name']} đang bị khoá/không hoạt động", {"vendor_status": vendor["status"]}))
    elif req["category"] not in cats:
        out.append(R("POL-03", "fail", f"{vendor['name']} không được phép cung cấp nhóm hàng '{req['category']}'", {"vendor_categories": cats}))
    else:
        out.append(R("POL-03", "pass", "Nhà cung cấp hợp lệ cho nhóm hàng", {"vendor_categories": cats}))
    vu = d.get("valid_until")
    if vu is None:
        out.append(R("POL-04", "needs_info", "Thiếu hạn hiệu lực báo giá"))
    elif vu < today:
        out.append(R("POL-04", "fail", f"Báo giá hết hiệu lực từ {vu} (ngày xét {today})", {"valid_until": vu, "today": today}))
    else:
        out.append(R("POL-04", "pass", f"Còn hiệu lực đến {vu}", {"valid_until": vu}))
    dd = d.get("delivery_days")
    if dd is None:
        out.append(R("POL-07", "needs_info", "Thiếu thời gian giao hàng"))
    elif dd > req["max_delivery_days"]:
        out.append(R("POL-07", "warn", f"Giao {dd} ngày > yêu cầu {req['max_delivery_days']} ngày (cần giải trình)",
                     {"delivery_days": dd, "max": req["max_delivery_days"]}))
    else:
        out.append(R("POL-07", "pass", f"Giao {dd} ngày ≤ {req['max_delivery_days']} ngày", {"delivery_days": dd}))
    minw = pol["POL-08"]["params"]["min_warranty_months"].get(req["category"], 0)
    w = d.get("warranty_months")
    if w is None:
        out.append(R("POL-08", "needs_info", "Thiếu thời hạn bảo hành"))
    elif w < minw:
        out.append(R("POL-08", "fail", f"Bảo hành {w} tháng < tối thiểu {minw} tháng", {"warranty_months": w, "min": minw}))
    else:
        out.append(R("POL-08", "pass", f"Bảo hành {w} tháng ≥ {minw} tháng", {"warranty_months": w, "min": minw}))
    return out


def evaluate_min_quotes(req, quotes, pol):
    p = pol["POL-02"]["params"]
    need = p["min_quotes_high"] if req["budget_vnd"] >= p["threshold_vnd"] else p["min_quotes_low"]
    usable = [q for q in quotes if q["status"] in ("ok", "incomplete")]
    pending = [q for q in quotes if q["status"] == "raw"]
    data = {"required": need, "have": len(usable), "pending_extraction": len(pending)}
    if len(usable) >= need:
        return R("POL-02", "pass", f"Có {len(usable)} báo giá ≥ yêu cầu {need}", data)
    if pending:
        return R("POL-02", "needs_info", f"Mới có {len(usable)}/{need} báo giá, còn {len(pending)} chưa trích xuất", data)
    return R("POL-02", "fail", f"Cần tối thiểu {need} báo giá, hiện có {len(usable)}", data)


def check_policy_budget(conn, request_id, quote_id=None):
    req = db.one(conn, "SELECT * FROM requests WHERE id=?", (request_id,))
    pol = load_policies(conn)
    quotes = [load_quote(r) for r in db.many(conn, "SELECT * FROM quotes WHERE request_id=? ORDER BY id", (request_id,))]
    vendors = {v["id"]: v for v in db.many(conn, "SELECT * FROM vendors")}
    per, eligible, blocked, needs = {}, [], {}, {}
    for q in quotes:
        if quote_id and q["id"] != quote_id:
            continue
        if q["status"] in ("raw", "extraction_failed"):
            per[q["id"]] = []
            needs[q["id"]] = [f"status:{q['status']}"]
            continue
        res = evaluate_quote(req, q, vendors[q["vendor_id"]], pol, config.ref_date())
        per[q["id"]] = res
        fails = [r["rule_id"] for r in res if r["status"] == "fail"]
        nis = [r["rule_id"] for r in res if r["status"] == "needs_info"] + [f"missing:{m}" for m in q["missing"]]
        if fails:
            blocked[q["id"]] = fails
        elif nis or q["status"] != "ok":
            needs[q["id"]] = nis or [f"status:{q['status']}"]
        else:
            eligible.append(q["id"])
    reqlvl = evaluate_min_quotes(req, quotes, pol)
    return {"request_id": request_id, "request_rules": [reqlvl], "quotes": per, "eligible_quote_ids": eligible,
            "blocked": blocked, "needs_info": needs}


def evaluate_approval(req, quote_total, approver, pol):
    """POL-05 hạn mức duyệt, POL-06 tách nhiệm vụ."""
    out = []
    lim = approver["approval_limit_vnd"] or 0
    if quote_total is None:
        out.append(R("POL-05", "needs_info", "Chưa có tổng chi phí để xét hạn mức"))
    elif quote_total > lim:
        out.append(R("POL-05", "fail", f"Giá trị {quote_total:,} VND vượt hạn mức duyệt {lim:,} VND".replace(",", "."),
                     {"total_vnd": quote_total, "limit": lim}))
    else:
        out.append(R("POL-05", "pass", "Trong hạn mức duyệt", {"total_vnd": quote_total, "limit": lim}))
    involved = {req["requester_id"], req.get("submitted_by")}
    if approver["id"] in involved:
        out.append(R("POL-06", "fail", "Người đề nghị/trình duyệt không được tự duyệt hồ sơ của mình", {"approver": approver["id"]}))
    else:
        out.append(R("POL-06", "pass", "Người duyệt độc lập với người đề nghị và người trình"))
    return out
