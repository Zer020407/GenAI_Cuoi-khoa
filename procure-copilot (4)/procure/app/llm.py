"""LLM client. Real: API tương thích OpenAI (OpenAI, Ollama /v1, vLLM...). Mock: CHỈ để test, luôn gắn nhãn mode='mock'."""
import json
import re
import time
import urllib.error
import urllib.request
from dataclasses import dataclass

from . import config


class LLMError(Exception):
    pass


class LLMUnavailable(LLMError):
    pass


@dataclass
class LLMResult:
    data: object
    tokens: int = 0
    latency_ms: int = 0


def _parse_json(text):
    t = text.strip()
    t = re.sub(r"^```(?:json)?\s*|\s*```$", "", t, flags=re.I)
    try:
        return json.loads(t)
    except json.JSONDecodeError:
        m = re.search(r"\{.*\}", t, re.S)
        if m:
            try:
                return json.loads(m.group(0))
            except json.JSONDecodeError:
                pass
    raise LLMError("LLM không trả JSON hợp lệ")


class LLM:
    mode = "real"

    def __init__(self):
        self.provider = config.env("LLM_PROVIDER", "openai")
        self.base = config.env("LLM_BASE_URL", "https://api.openai.com/v1").rstrip("/")
        self.key = config.env("LLM_API_KEY", "")
        self.model = config.env("LLM_MODEL", "gpt-4o-mini")
        self.embed_model = config.env("EMBED_MODEL", "")
        self.timeout = int(config.env("LLM_TIMEOUT", "60"))
        if self.provider != "ollama" and not self.key:
            raise LLMUnavailable("Thiếu LLM_API_KEY (xem .env.example). Dùng LLM_PROVIDER=ollama cho model local.")

    @staticmethod
    def _wait_seconds(headers, text, attempt):
        """Thời gian chờ khi bị giới hạn lượt: ưu tiên Retry-After, rồi 'try again in Xs', rồi lùi dần."""
        try:
            w = float(headers.get("retry-after"))
        except (TypeError, ValueError):
            m = re.search(r"try again in\s+([\d.]+)\s*(ms|s|m)\b", text or "", re.I)
            if m:
                w = float(m.group(1)) * {"ms": 0.001, "s": 1, "m": 60}[m.group(2).lower()]
            else:
                w = 2 ** attempt * 2
        return min(max(w + 0.5, 0.5), 45.0)

    def _post(self, path, body):
        data = json.dumps(body).encode()
        headers = {"Content-Type": "application/json", "Accept": "application/json",
                   "User-Agent": "Mozilla/5.0 (compatible; ProcureCopilot/1.0; +python-urllib)",
                   "Authorization": f"Bearer {self.key or 'ollama'}"}
        last = None
        for attempt in range(5):
            try:
                with urllib.request.urlopen(urllib.request.Request(self.base + path, data=data, headers=headers), timeout=self.timeout) as r:
                    return json.loads(r.read().decode())
            except urllib.error.HTTPError as e:
                text = e.read().decode()
                if e.code in (429, 500, 502, 503) and attempt < 4:
                    time.sleep(self._wait_seconds(e.headers, text, attempt)); last = f"HTTP {e.code}"; continue
                raise LLMUnavailable(f"LLM HTTP {e.code}: {text[:200]}")
            except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
                last = e
                if attempt < 2:
                    time.sleep(1.0 + attempt); continue
                break
        raise LLMUnavailable(f"Không gọi được LLM sau nhiều lần thử: {last}")

    def chat_json(self, task, system, user, temperature=0.0):
        t0 = time.time()
        out = self._post("/chat/completions", {
            "model": self.model, "temperature": temperature,
            "response_format": {"type": "json_object"},
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]})
        try:
            text = out["choices"][0]["message"]["content"]
        except (KeyError, IndexError):
            raise LLMError("Phản hồi LLM sai định dạng")
        tokens = (out.get("usage") or {}).get("total_tokens", 0)
        return LLMResult(_parse_json(text), tokens, int((time.time() - t0) * 1000))

    def chat_text(self, system, user):
        t0 = time.time()
        out = self._post("/chat/completions", {
            "model": self.model, "temperature": 0,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]})
        return LLMResult(out["choices"][0]["message"]["content"],
                         (out.get("usage") or {}).get("total_tokens", 0), int((time.time() - t0) * 1000))

    def embed(self, texts):
        """Tùy chọn (EMBED_MODEL). Trả None nếu không cấu hình hoặc lỗi -> RAG dùng BM25."""
        if not self.embed_model:
            return None
        try:
            out = self._post("/embeddings", {"model": self.embed_model, "input": texts})
            return [d["embedding"] for d in out["data"]]
        except Exception:
            return None


# --------------------------------------------------------------------------- MOCK (chỉ để test)
_LABELS = {
    "product": r"(?:sản phẩm|mặt hàng|product|item)",
    "quantity": r"(?:số lượng|quantity|qty)",
    "unit_price": r"(?:đơn giá|unit price|price)",
    "tax_rate": r"(?:vat|thuế)",
    "shipping_fee": r"(?:phí vận chuyển|phí giao hàng|shipping)",
    "delivery_days": r"(?:thời gian giao hàng|thời gian giao|giao hàng trong|delivery)",
    "warranty_months": r"(?:bảo hành|warranty)",
    "payment_terms_days": r"(?:thanh toán|payment)",
    "valid_until": r"(?:hiệu lực đến|hiệu lực|valid until|valid)",
    "total_stated": r"(?:tổng cộng|tổng giá trị|total)",
}


def _vn_number(s):
    s = s.strip()
    if re.search(r"\d\.\d{3}(\D|$)", s):          # 22.500.000
        s = s.replace(".", "").replace(",", ".")
    else:
        s = s.replace(",", "")
    m = re.search(r"\d+(?:\.\d+)?", s)
    return float(m.group(0)) if m else None


class MockLLM:
    """Bộ giả lập xác định, KHÔNG phải đo chất lượng LLM. fail='bad_schema'|'down'|None."""
    mode = "mock"
    embed_model = ""

    def __init__(self, fail=None, fail_times=99):
        self.fail, self.fail_times, self.calls = fail, fail_times, 0

    def embed(self, texts):
        return None

    def chat_json(self, task, system, user, temperature=0.0):
        self.calls += 1
        if self.fail == "down":
            raise LLMUnavailable("mock: LLM không khả dụng")
        if self.fail == "bad_schema" and self.calls <= self.fail_times:
            return LLMResult({"unit_price": "không rõ", "quantity": "mười"}, 50, 1)
        if task == "extract_quote":
            return LLMResult(self._extract(user), 400, 1)
        if task == "plan":
            return LLMResult({"clause_queries": ["điều khoản bảo hành", "phạt giao hàng trễ"],
                              "focus": "bảo hành và giao hàng"}, 120, 1)
        if task == "recommend":
            return LLMResult(self._recommend(user), 300, 1)
        if task == "baseline":
            p = json.loads(user)
            best = min(p["quotes"], key=lambda q: (MockLLM._extract(f"<document>{q['text']}</document>").get("unit_price") or 1e30))
            return LLMResult({"recommended_quote_id": best["quote_id"]}, 200, 1)
        raise LLMError(f"mock: task lạ {task}")

    def chat_text(self, system, user):
        return LLMResult("mock", 1, 1)

    @staticmethod
    def _extract(user):
        m = re.search(r"<document>(.*?)</document>", user, re.S)
        text = m.group(1) if m else user
        out = {k: None for k in _LABELS}
        for line in text.splitlines():
            if ":" not in line:
                continue
            label, val = line.split(":", 1)
            l = label.lower().strip()
            for k, pat in _LABELS.items():
                if out[k] is None and re.fullmatch(r".*" + pat + r".*", l):
                    out[k] = val.strip(); break
        res = {"product": out["product"], "currency": None, "tax_included": None}
        for k in ("quantity", "delivery_days", "warranty_months", "payment_terms_days", "shipping_fee", "total_stated"):
            res[k] = _vn_number(out[k]) if out[k] else None
        up = out["unit_price"] or ""
        res["unit_price"] = _vn_number(up) if up else None
        for c in ("VND", "USD", "EUR"):
            if c in up.upper() or c in (text.upper() if res["unit_price"] and not up else ""):
                res["currency"] = c; break
        if re.search(r"đã (?:bao )?gồm|đã bao gồm|inclusive|incl", up, re.I):
            res["tax_included"] = True
        elif re.search(r"chưa (?:bao )?gồm|chưa bao gồm|exclusive|excl", up, re.I):
            res["tax_included"] = False
        t = out["tax_rate"]
        res["tax_rate"] = (_vn_number(t) / 100.0) if t and "%" in t else (_vn_number(t) if t else None)
        v = out["valid_until"]
        mm = re.search(r"\d{4}-\d{2}-\d{2}|\d{2}/\d{2}/\d{4}", v or "")
        res["valid_until"] = mm.group(0) if mm else None
        return res

    @staticmethod
    def _recommend(user):
        p = json.loads(user)
        top = p["ranking"][0]
        reasons = [{"text": f"Điểm tổng {top['total_score']} cao nhất; tổng chi phí {top['total_vnd_fmt']}.",
                    "ref": top["quote_id"]}]
        return {"summary": f"Đề xuất báo giá {top['quote_id']} ({top['vendor_name']}) theo scorecard.",
                "recommended_quote_id": top["quote_id"], "reasons": reasons, "risks": p.get("risks", [])}


def get_llm():
    provider = config.env("LLM_PROVIDER", "openai")
    if provider == "mock":
        return MockLLM()
    return LLM()
