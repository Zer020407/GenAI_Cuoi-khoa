"""In danh sách model mà KHOÁ CỦA BẠN đang dùng được (đọc .env). Chạy: python list_models.py"""
import json
import sys
import urllib.error
import urllib.request

from app import config

base = config.env("LLM_BASE_URL", "https://api.openai.com/v1").rstrip("/")
key = config.env("LLM_API_KEY", "")
if not key:
    sys.exit("Chưa thấy LLM_API_KEY trong file .env")
req = urllib.request.Request(base + "/models", headers={
    "Authorization": "Bearer " + key, "Accept": "application/json",
    "User-Agent": "Mozilla/5.0 (compatible; ProcureCopilot/1.0; +python-urllib)"})
try:
    with urllib.request.urlopen(req, timeout=30) as r:
        data = json.loads(r.read().decode())["data"]
except urllib.error.HTTPError as e:
    sys.exit(f"Lỗi {e.code}: {e.read().decode()[:300]}")
skip = ("whisper", "tts", "guard", "orpheus", "playai", "embed", "distil-whisper")
ids = sorted(m["id"] for m in data if not any(s in m["id"].lower() for s in skip))
print(f"Model đang dùng được với khoá của bạn ({len(ids)}):\n")
for i in ids:
    print("  " + i)
print("\nChép MỘT tên ở trên vào dòng LLM_MODEL= trong file .env")
print("Ưu tiên tên có chữ 'instruct' hoặc 'llama'. Tránh 'compound' (không phải model thường).")
