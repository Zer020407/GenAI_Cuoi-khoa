"""Cấu hình: đọc .env (không cần thư viện ngoài) + hằng số nghiệp vụ."""
import os
import pathlib

ROOT = pathlib.Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"


def _load_env():
    p = ROOT / ".env"
    if not p.exists():
        return
    for line in p.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


_load_env()


def env(name, default=None):
    return os.environ.get(name, default)


def db_path():
    return env("DB_PATH", str(DATA_DIR / "procurement.db"))


def ref_date():
    """Ngày tham chiếu cố định để kết quả đánh giá tái lập được."""
    return env("REF_DATE", "2026-11-02")


# Tỷ giá GIẢ LẬP, có ngày tham chiếu (đề: không cần dữ liệu thị trường trực tiếp).
FX = {"VND": 1.0, "USD": 25000.0, "EUR": 27500.0}
FX_REF_DATE = "2026-10-01"

CATEGORIES = {
    "it_equipment": "Thiết bị CNTT",
    "furniture": "Nội thất",
    "supplies": "Văn phòng phẩm",
    "software": "Phần mềm / bản quyền",
}

MAX_STEPS = int(env("AGENT_MAX_STEPS", "14"))
