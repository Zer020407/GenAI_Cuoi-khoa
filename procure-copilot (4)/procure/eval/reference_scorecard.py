"""Bản tham chiếu ĐỘC LẬP để đối chiếu (không import app.scorecard): tính bằng phân số chính xác, làm tròn half-up bằng số nguyên."""
import json
import math
from fractions import Fraction as Fr

FX = {"VND": 1, "USD": 25000, "EUR": 27500}
MINW = {"it_equipment": 12, "furniture": 12, "supplies": 0, "software": 0}
W = {"cost": Fr(35, 100), "delivery": Fr(20, 100), "warranty": Fr(15, 100), "payment": Fr(15, 100), "risk": Fr(15, 100)}


def total_vnd(q):
    sub = Fr(str(q["unit_price"])) * q["quantity"]
    gross = sub if q["tax_included"] else sub * (1 + Fr(str(q["tax_rate"])))
    return (gross + Fr(str(q["shipping_fee"]))) * FX[q["currency"]]


def rank(req, quotes, vendors, today):
    """quotes: [{id, vendor_id, data}] -> (ranking [(id, score)], excluded [id])."""
    ok, excl = [], []
    for q in quotes:
        d, v = q["data"], vendors[q["vendor_id"]]
        t = total_vnd(d)
        bad = (t > req["budget_vnd"] or v["status"] != "active" or req["category"] not in json.loads(v["categories"])
               or d["valid_until"] < today or d["warranty_months"] < MINW[req["category"]])
        (excl if bad else ok).append((q, t, v))
    if not ok:
        return [], [q["id"] for q in quotes]
    def mm(vals, hb):
        lo, hi = min(vals), max(vals)
        return [Fr(1)] * len(vals) if lo == hi else [((x - lo) / (hi - lo)) if hb else ((hi - x) / (hi - lo)) for x in vals]
    def ratio(vals):
        mx = max(vals)
        return [Fr(x) / mx if mx > 0 else Fr(1) for x in vals]
    cost = mm([t for _, t, _ in ok], False)
    dl = mm([q["data"]["delivery_days"] for q, _, _ in ok], False)
    wr = ratio([q["data"]["warranty_months"] for q, _, _ in ok])
    pm = ratio([q["data"]["payment_terms_days"] for q, _, _ in ok])
    out = []
    for i, (q, t, v) in enumerate(ok):
        s = 100 * (W["cost"] * cost[i] + W["delivery"] * dl[i] + W["warranty"] * wr[i] + W["payment"] * pm[i] + W["risk"] * (1 - Fr(str(v["risk_score"]))))
        cents = math.floor(s * 100 + Fr(1, 2))
        out.append((q["id"], cents / 100, t))
    out.sort(key=lambda x: (-x[1], x[2], x[0]))
    return [(a, b) for a, b, _ in out], [q["id"] for q, _, _ in excl]
