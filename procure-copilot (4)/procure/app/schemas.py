"""Validate đầu ra LLM / dữ liệu nhập theo schema (thuần Python, không cần pydantic)."""
import datetime as dt
import re

from . import config

REQUIRED = ["quantity", "unit_price", "currency", "tax_rate", "tax_included", "shipping_fee",
            "delivery_days", "warranty_months", "payment_terms_days", "valid_until"]
OPTIONAL = ["product", "total_stated", "notes"]


def _num(v, name):
    if v is None or v == "":
        return None
    if isinstance(v, bool):
        raise ValueError(f"{name}: không phải số")
    if isinstance(v, (int, float)):
        return float(v)
    if isinstance(v, str):
        s = v.strip().replace(" ", "")
        if re.fullmatch(r"-?\d+(\.\d+)?", s):
            return float(s)
    raise ValueError(f"{name}: không phải số ({v!r})")


def _date(v):
    if v is None or v == "":
        return None
    s = str(v).strip()
    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y"):
        try:
            return dt.datetime.strptime(s, fmt).date().isoformat()
        except ValueError:
            pass
    raise ValueError(f"valid_until: ngày không hợp lệ ({v!r})")


def validate_quote(d):
    """Trả (clean, errors). Trường không có -> None (sẽ vào danh sách thiếu), sai kiểu -> lỗi."""
    errors, clean = [], {}
    if not isinstance(d, dict):
        return {}, ["đầu ra không phải object JSON"]
    for f in ("quantity", "delivery_days", "warranty_months", "payment_terms_days"):
        try:
            x = _num(d.get(f), f)
            if x is not None:
                if x < 0 or (f == "quantity" and x <= 0) or x != int(x):
                    raise ValueError(f"{f}: giá trị không hợp lệ ({d.get(f)!r})")
                x = int(x)
            clean[f] = x
        except ValueError as e:
            errors.append(str(e)); clean[f] = None
    for f in ("unit_price", "shipping_fee", "total_stated"):
        try:
            x = _num(d.get(f), f)
            if x is not None and x < 0:
                raise ValueError(f"{f}: không được âm")
            clean[f] = x
        except ValueError as e:
            errors.append(str(e)); clean[f] = None
    try:
        t = _num(d.get("tax_rate"), "tax_rate")
        if t is not None:
            if 1 < t <= 100:
                t = t / 100.0
            if not 0 <= t <= 1:
                raise ValueError(f"tax_rate: ngoài khoảng cho phép ({d.get('tax_rate')!r})")
        clean["tax_rate"] = t
    except ValueError as e:
        errors.append(str(e)); clean["tax_rate"] = None
    cur = d.get("currency")
    if cur in (None, ""):
        clean["currency"] = None
    elif str(cur).upper() in config.FX:
        clean["currency"] = str(cur).upper()
    else:
        errors.append(f"currency: không hỗ trợ ({cur!r})"); clean["currency"] = None
    ti = d.get("tax_included")
    if ti is None or ti == "":
        clean["tax_included"] = None
    elif isinstance(ti, bool):
        clean["tax_included"] = ti
    elif str(ti).lower() in ("true", "false"):
        clean["tax_included"] = str(ti).lower() == "true"
    else:
        errors.append(f"tax_included: phải là true/false ({ti!r})"); clean["tax_included"] = None
    try:
        clean["valid_until"] = _date(d.get("valid_until"))
    except ValueError as e:
        errors.append(str(e)); clean["valid_until"] = None
    clean["product"] = (str(d["product"])[:200] if d.get("product") else None)
    clean["notes"] = (str(d["notes"])[:500] if d.get("notes") else None)
    return clean, errors


def missing_fields(clean):
    return [f for f in REQUIRED if clean.get(f) is None]


def compute_total_vnd(c):
    """Tổng chi phí quy về VND. None nếu thiếu dữ liệu. Công thức công bố:
    gross = đơn giá × SL (×(1+VAT) nếu đơn giá CHƯA gồm VAT); total = (gross + phí giao) × tỷ giá."""
    need = ["unit_price", "quantity", "currency", "tax_rate", "tax_included", "shipping_fee"]
    if any(c.get(k) is None for k in need):
        return None
    sub = c["unit_price"] * c["quantity"]
    gross = sub if c["tax_included"] else sub * (1 + c["tax_rate"])
    return int(round((gross + c["shipping_fee"]) * config.FX[c["currency"]]))


def validate_plan(d):
    if not isinstance(d, dict):
        raise ValueError("plan không phải object")
    qs = d.get("clause_queries", [])
    if not isinstance(qs, list) or len(qs) > 3:
        raise ValueError("clause_queries phải là list tối đa 3 phần tử")
    out = []
    for q in qs:
        if not isinstance(q, str) or not q.strip() or len(q) > 120:
            raise ValueError("clause_queries chứa truy vấn không hợp lệ")
        out.append(q.strip())
    focus = d.get("focus", "")
    if not isinstance(focus, str):
        raise ValueError("focus phải là chuỗi")
    return {"clause_queries": out, "focus": focus[:300]}


def validate_recommendation(d):
    if not isinstance(d, dict):
        raise ValueError("recommendation không phải object")
    for k in ("summary", "recommended_quote_id"):
        if not isinstance(d.get(k), str) or not d[k].strip():
            raise ValueError(f"thiếu {k}")
    reasons = d.get("reasons")
    if not isinstance(reasons, list) or not reasons:
        raise ValueError("reasons phải là list không rỗng")
    for r in reasons:
        if not isinstance(r, dict) or not isinstance(r.get("text"), str) or not isinstance(r.get("ref"), str):
            raise ValueError("mỗi reason cần text và ref")
    risks = d.get("risks", [])
    if not isinstance(risks, list) or any(not isinstance(x, str) for x in risks):
        raise ValueError("risks phải là list chuỗi")
    return {"summary": d["summary"].strip(), "recommended_quote_id": d["recommended_quote_id"].strip(),
            "reasons": [{"text": r["text"].strip(), "ref": r["ref"].strip()} for r in reasons],
            "risks": [x.strip() for x in risks]}
