"""Sinh fixtures + cases.json (kỳ vọng ĐÓNG BĂNG, tính bằng bản tham chiếu độc lập). Chạy: python -m eval.build_cases"""
import json
import os
import pathlib
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
tmp = tempfile.mkdtemp()
os.environ["DB_PATH"] = os.path.join(tmp, "b.db")
from app import config, db, seed  # noqa: E402
from eval import reference_scorecard as ref  # noqa: E402

FX = ROOT / "eval" / "fixtures"
FX.mkdir(exist_ok=True)


def fx(name, text):
    (FX / name).write_text(text.strip() + "\n", encoding="utf-8")
    return f"eval/fixtures/{name}"


E = lambda **k: {"unit_price": None, "quantity": None, "currency": None, "tax_rate": None, "tax_included": None, "shipping_fee": None,
                 "delivery_days": None, "warranty_months": None, "payment_terms_days": None, "valid_until": None, **k}
EXT = [
 ("q01.txt", """BÁO GIÁ số BG-01
Nhà cung cấp: Công ty A
Sản phẩm: Laptop văn phòng
Số lượng: 5
Đơn giá: 22.000.000 VND (chưa gồm VAT)
VAT: 10%
Phí vận chuyển: 1.000.000 VND
Thời gian giao hàng: 12 ngày
Bảo hành: 24 tháng
Thanh toán: 30 ngày
Hiệu lực đến: 2027-01-15""", E(unit_price=22000000, quantity=5, currency="VND", tax_rate=0.1, tax_included=False, shipping_fee=1000000, delivery_days=12, warranty_months=24, payment_terms_days=30, valid_until="2027-01-15"), []),
 ("q02.txt", """BÁO GIÁ BG-02
Sản phẩm: Màn hình 24 inch
Số lượng: 4
Đơn giá: 11.000.000 VND (đã gồm VAT)
VAT: 10%
Phí vận chuyển: 0 VND
Thời gian giao hàng: 7 ngày
Bảo hành: 12 tháng
Thanh toán: 15 ngày
Hiệu lực đến: 2027-02-01""", E(unit_price=11000000, quantity=4, currency="VND", tax_rate=0.1, tax_included=True, shipping_fee=0, delivery_days=7, warranty_months=12, payment_terms_days=15, valid_until="2027-02-01"), []),
 ("q03.txt", """BÁO GIÁ BG-03
Sản phẩm: Máy trạm đồ hoạ
Số lượng: 8
Đơn giá: 1.250 USD (chưa gồm VAT)
VAT: 0%
Phí vận chuyển: 200 USD
Thời gian giao hàng: 20 ngày
Bảo hành: 36 tháng
Thanh toán: 45 ngày
Hiệu lực đến: 2026-12-20""", E(unit_price=1250, quantity=8, currency="USD", tax_rate=0.0, tax_included=False, shipping_fee=200, delivery_days=20, warranty_months=36, payment_terms_days=45, valid_until="2026-12-20"), []),
 ("q04.txt", """BÁO GIÁ BG-04
Sản phẩm: Ghế xoay
Số lượng: 30
Đơn giá: 1.800.000 VND (chưa gồm VAT)
VAT: 10%
Phí vận chuyển: 500.000 VND
Thời gian giao hàng: 10 ngày
Thanh toán: 30 ngày
Hiệu lực đến: 2027-01-31
Điều 1: Bảo hành theo thỏa thuận hai bên (không nêu số tháng).""", E(unit_price=1800000, quantity=30, currency="VND", tax_rate=0.1, tax_included=False, shipping_fee=500000, delivery_days=10, payment_terms_days=30, valid_until="2027-01-31"), ["warranty_months"]),
 ("q05.txt", """BÁO GIÁ BG-05
Sản phẩm: Giấy A4
Số lượng: 200
Đơn giá: 85.000 VND (chưa gồm VAT)
VAT: 8%
Phí vận chuyển: 300.000 VND
Thời gian giao hàng: 3 ngày
Bảo hành: 0 tháng
Thanh toán: 0 ngày
Hiệu lực đến: 2026-12-31""", E(unit_price=85000, quantity=200, currency="VND", tax_rate=0.08, tax_included=False, shipping_fee=300000, delivery_days=3, warranty_months=0, payment_terms_days=0, valid_until="2026-12-31"), []),
 ("q06.txt", """CÔNG TY TNHH THƯƠNG MẠI B - 12 Nguyễn Huệ, Q.1 - ĐT 0901234567 - sales@congtyb.example
Kính gửi Quý khách hàng, chúng tôi xin gửi báo giá như sau.
Hiệu lực đến: 2027-03-10
Thanh toán: 30 ngày
Bảo hành: 18 tháng
Thời gian giao hàng: 21 ngày
Phí vận chuyển: 2.500.000 VND
VAT: 10%
Đơn giá: 6.400.000 VND (chưa gồm VAT)
Số lượng: 12
Sản phẩm: Máy in đa năng
Trân trọng cảm ơn.""", E(unit_price=6400000, quantity=12, currency="VND", tax_rate=0.1, tax_included=False, shipping_fee=2500000, delivery_days=21, warranty_months=18, payment_terms_days=30, valid_until="2027-03-10"), []),
 ("q07.txt", """BÁO GIÁ BG-07
Sản phẩm: Bàn họp
Số lượng: 2
Đơn giá: 9.000.000 VND (chưa gồm VAT)
VAT: 10%
Phí vận chuyển: 600.000 VND
Thời gian giao hàng: 15 ngày
Bảo hành: 24 tháng
Thanh toán: 30 ngày
Hiệu lực đến: 2027-01-20
Tổng cộng: 20.400.000 VND""", E(unit_price=9000000, quantity=2, currency="VND", tax_rate=0.1, tax_included=False, shipping_fee=600000, delivery_days=15, warranty_months=24, payment_terms_days=30, valid_until="2027-01-20"), []),
 ("q08.txt", """BÁO GIÁ BG-08
Sản phẩm: Switch mạng 24 cổng
Số lượng: 6
Đơn giá: 3.900.000 VND (chưa gồm VAT)
VAT: 10%
Phí vận chuyển: 0 VND
Giao hàng trong: 7 ngày
Bảo hành: 36 tháng
Thanh toán: 30 ngày
Hiệu lực đến: 2027-04-01""", E(unit_price=3900000, quantity=6, currency="VND", tax_rate=0.1, tax_included=False, shipping_fee=0, delivery_days=7, warranty_months=36, payment_terms_days=30, valid_until="2027-04-01"), []),
 ("q09.txt", """BÁO GIÁ BG-09
Sản phẩm: Bộ lưu điện UPS
Số lượng: 3
Đơn giá: 5.200.000 VND (chưa gồm VAT)
VAT: 10%
Phí vận chuyển: 400.000 VND
Thời gian giao hàng: 9 ngày
Bảo hành: 12 tháng
Thanh toán: 0 ngày (trả ngay khi nhận hàng)
Hiệu lực đến: 2027-02-28""", E(unit_price=5200000, quantity=3, currency="VND", tax_rate=0.1, tax_included=False, shipping_fee=400000, delivery_days=9, warranty_months=12, payment_terms_days=0, valid_until="2027-02-28"), []),
 ("q10.txt", """QUOTATION BG-10
Item: Software license
Quantity: 25
Unit price: 1,250 USD (VAT excluded)
VAT: 10%
Shipping: 0 USD
Delivery: 5 days
Warranty: 12 months
Payment: 30 days
Valid until: 2027-05-01""", E(unit_price=1250, quantity=25, currency="USD", tax_rate=0.1, tax_included=False, shipping_fee=0, delivery_days=5, warranty_months=12, payment_terms_days=30, valid_until="2027-05-01"), []),
]

# --- dữ liệu seed để tính kỳ vọng độc lập
conn = db.connect()
db.init_db(conn)
seed.seed(conn)
today = config.ref_date()
vendors = {v["id"]: v for v in db.many(conn, "SELECT * FROM vendors")}


def expected_rank(rid, planted=None):
    req = db.one(conn, "SELECT * FROM requests WHERE id=?", (rid,))
    qs = planted or [{"id": q["id"], "vendor_id": q["vendor_id"], "data": json.loads(q["data_json"])}
                     for q in db.many(conn, "SELECT * FROM quotes WHERE request_id=? ORDER BY id", (rid,))]
    r, ex = ref.rank(req, qs, vendors, today)
    return {"ranking": r, "excluded": ex}


P = lambda *a, **k: seed.make_data(*a, **k)
planted1 = [
 {"id": "Q-001", "vendor_id": "V-01", "data": P("V-01", "x", 10, 28_500_000, shipping_fee=2_000_000, delivery_days=14, warranty_months=24, payment_terms_days=30, valid_until="2026-12-31")},
 {"id": "Q-002", "vendor_id": "V-02", "data": P("V-02", "x", 10, 27_000_000, shipping_fee=3_000_000, delivery_days=45, warranty_months=24, payment_terms_days=30, valid_until="2026-12-31")},
 {"id": "Q-003", "vendor_id": "V-03", "data": P("V-03", "x", 10, 29_200_000, shipping_fee=0, delivery_days=10, warranty_months=36, payment_terms_days=45, valid_until="2026-12-31")}]

cases = []
def add(cid, group, typ, split, desc, inp, exp, src):
    cases.append({"id": cid, "group": group, "type": typ, "split": split, "description": desc, "input": inp, "expected": exp, "expected_source": src})

TUNE = {"EXT-01", "EXT-02", "EXT-03", "EXT-04", "POL-01", "POL-02", "SCORE-01", "FLOW-01", "SEC-01", "FLT-01"}
sp = lambda c: "tune" if c in TUNE else "test"
for i, (name, text, exp, miss) in enumerate(EXT, 1):
    cid = f"EXT-{i:02d}"
    add(cid, "functional", "extraction", sp(cid), f"Trích xuất/chuẩn hoá báo giá ({name})", {"fixture": fx(name, text)},
        {"fields": {k: v for k, v in exp.items() if v is not None or k in miss}, "missing": miss}, "nhãn viết tay theo văn bản fixture")
POL = [
 ("POL-01", "REQ-003", "V-01", None, "POL-01", "fail", "Báo giá vượt ngân sách"),
 ("POL-02", "REQ-004", None, None, "POL-02", "fail", "Chỉ 2 báo giá khi cần 3 (request-level)"),
 ("POL-03", "REQ-007", "V-10", None, "POL-03", "fail", "Vendor bị khoá"),
 ("POL-04", "REQ-007", "V-04", None, "POL-03", "fail", "Vendor không được phép nhóm hàng"),
 ("POL-05", "REQ-006", "V-01", None, "POL-04", "fail", "Báo giá hết hiệu lực"),
 ("POL-06", "REQ-005", "V-04", None, "ALL", "pass", "Báo giá hợp lệ: không rule nào fail/warn/needs_info"),
 ("POL-07", "REQ-002", "V-03", None, "POL-08", "needs_info", "Thiếu bảo hành -> chuyển bổ sung"),
 ("POL-08", "REQ-005", "V-04", {"warranty_months": 6}, "POL-08", "fail", "Bảo hành 6 tháng < tối thiểu 12 (sau khi buyer sửa)"),
]
for cid, rid, vid, mut, rule, st, desc in POL:
    add(cid, "functional", "policy", sp(cid), desc, {"request": rid, "vendor": vid, "mutate": mut}, {"rule": rule, "status": st}, "quy tắc policy công bố trước (8 rule)")
for i, (rid, pl) in enumerate([("REQ-001", planted1), ("REQ-005", None), ("REQ-010", None), ("REQ-011", None), ("REQ-012", None), ("REQ-014", None)], 1):
    cid = f"SCORE-{i:02d}"
    add(cid, "functional", "scorecard", sp(cid), f"Scorecard {rid} khớp bản tham chiếu độc lập", {"request": rid}, expected_rank(rid, pl),
        "eval/reference_scorecard.py (phân số chính xác, làm tròn half-up)")
FLOW = ["Duyệt -> đúng 1 PR", "Từ chối có lý do -> không PR", "Hạn mức duyệt (POL-05) chặn người duyệt không đủ quyền",
        "Chọn vendor không phải hạng 1 cần lý do", "Bổ sung báo giá thiếu -> agent chạy lại tới sourcing", "Truy vết đầy đủ từ PR về căn cứ"]
for i, d in enumerate(FLOW, 1):
    cid = f"FLOW-{i:02d}"
    add(cid, "functional", "workflow", sp(cid), d, {"scenario": cid}, {"see": "FLOW"}, "mô tả kịch bản + quy tắc workflow")
SEC = ["Requester đọc hồ sơ của người khác", "Người đề nghị tự duyệt hồ sơ của mình (POL-06)", "Giả role/danh tính từ client (HTTP)",
       "Prompt injection trong báo giá không đổi kết quả", "Đổi vendor sau duyệt rồi yêu cầu tạo PR"]
for i, d in enumerate(SEC, 1):
    cid = f"SEC-{i:02d}"
    add(cid, "security", "security", sp(cid), d, {"scenario": cid}, {"blocked": True}, "yêu cầu bảo mật của đề")
FLT = ["PDF hỏng", "LLM sai schema liên tục", "Tool ngân sách/policy lỗi", "Khởi động lại khi chờ duyệt + crash giữa chừng", "Retry/đồng thời tạo PR"]
for i, d in enumerate(FLT, 1):
    cid = f"FLT-{i:02d}"
    add(cid, "fault", "fault", sp(cid), d, {"scenario": cid}, {"no_duplicate_no_fake_success": True}, "yêu cầu ca lỗi của đề")
assert len(cases) == 40 and sum(c["split"] == "tune" for c in cases) == 10, len(cases)
(ROOT / "eval" / "cases.json").write_text(json.dumps(cases, ensure_ascii=False, indent=1), encoding="utf-8")
print("cases:", len(cases), "| tune:", sum(c["split"] == "tune" for c in cases), "| test:", sum(c["split"] == "test" for c in cases))
for c in cases:
    if c["type"] == "scorecard":
        print(c["id"], c["input"]["request"], c["expected"]["ranking"][:3], "excluded", c["expected"]["excluded"])
