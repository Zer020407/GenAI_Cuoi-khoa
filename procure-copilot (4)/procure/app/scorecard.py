"""Scorecard đa tiêu chí, công thức công bố, backend tính (LLM không tự tính điểm)."""
import hashlib
from decimal import Decimal, ROUND_HALF_UP

from . import db

WEIGHTS = {"cost": 0.35, "delivery": 0.20, "warranty": 0.15, "payment": 0.15, "risk": 0.15}
FORMULA = ("Điểm = 100 × Σ(trọng số × điểm tiêu chí [0..1]). cost/delivery: min-max đảo chiều trên các báo giá hợp lệ; "
           "warranty/payment: giá trị ÷ giá trị lớn nhất; risk: 1 − risk_score nhà cung cấp. Làm tròn 2 chữ số (half-up) SAU khi cộng. "
           "Đồng điểm: tổng chi phí thấp hơn, rồi mã báo giá.")


def r2(x):
    return float(Decimal(repr(x)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def _minmax(vals, higher_better):
    lo, hi = min(vals), max(vals)
    if hi == lo:
        return [1.0] * len(vals)
    return [((v - lo) / (hi - lo)) if higher_better else ((hi - v) / (hi - lo)) for v in vals]


def _ratio(vals):
    mx = max(vals)
    return [(v / mx) if mx > 0 else 1.0 for v in vals]


def compute(items, weights=None):
    """items: [{quote_id, vendor_id, vendor_name, total_vnd, delivery_days, warranty_months, payment_terms_days, risk_score}]"""
    w = weights or WEIGHTS
    if not items:
        return {"weights": w, "formula": FORMULA, "rows": []}
    crit = {
        "cost": _minmax([i["total_vnd"] for i in items], False),
        "delivery": _minmax([i["delivery_days"] for i in items], False),
        "warranty": _ratio([i["warranty_months"] for i in items]),
        "payment": _ratio([i["payment_terms_days"] for i in items]),
        "risk": [1 - i["risk_score"] for i in items],
    }
    rows = []
    for idx, it in enumerate(items):
        scores = {k: crit[k][idx] for k in w}
        total = r2(100 * sum(w[k] * scores[k] for k in w))
        rows.append({**it, "scores": {k: round(v, 4) for k, v in scores.items()}, "total_score": total})
    rows.sort(key=lambda r: (-r["total_score"], r["total_vnd"], r["quote_id"]))
    for i, r in enumerate(rows, 1):
        r["rank"] = i
    return {"weights": w, "formula": FORMULA, "rows": rows}


def inputs_hash(conn, request_id):
    qs = db.many(conn, "SELECT id, data_json, status FROM quotes WHERE request_id=? ORDER BY id", (request_id,))
    vs = db.many(conn, "SELECT id, risk_score, status FROM vendors ORDER BY id")
    return hashlib.sha256(db.jdump([qs, vs]).encode()).hexdigest()[:24]


def latest(conn, request_id):
    r = db.one(conn, "SELECT * FROM scorecards WHERE request_id=? ORDER BY id DESC LIMIT 1", (request_id,))
    if not r:
        return None
    import json
    return {"fresh": r["inputs_hash"] == inputs_hash(conn, request_id), "created_at": r["created_at"],
            **json.loads(r["result_json"])}
