"""Mật khẩu (PBKDF2), token ký HMAC. Danh tính/role luôn lấy từ DB theo token, không tin client."""
import base64
import hashlib
import hmac
import secrets
import time

from . import config


def hash_password(pw, salt=None):
    salt = salt or secrets.token_hex(8)
    dk = hashlib.pbkdf2_hmac("sha256", pw.encode(), salt.encode(), 60_000)
    return f"{salt}${dk.hex()}"


def verify_password(pw, stored):
    try:
        salt, _ = stored.split("$", 1)
    except ValueError:
        return False
    return hmac.compare_digest(hash_password(pw, salt), stored)


def _secret():
    s = config.env("SECRET_KEY")
    if s:
        return s.encode()
    f = config.DATA_DIR / ".secret"
    config.DATA_DIR.mkdir(parents=True, exist_ok=True)
    if not f.exists():
        f.write_text(secrets.token_hex(32))
    return f.read_text().strip().encode()


def _b64(b):
    return base64.urlsafe_b64encode(b).decode().rstrip("=")


def make_token(user_id, ttl=8 * 3600):
    payload = f"{user_id}.{int(time.time()) + ttl}"
    sig = hmac.new(_secret(), payload.encode(), hashlib.sha256).hexdigest()
    return f"{_b64(payload.encode())}.{sig}"


def parse_token(token):
    """Trả user_id nếu token hợp lệ và chưa hết hạn, ngược lại None."""
    try:
        p, sig = token.split(".", 1)
        payload = base64.urlsafe_b64decode(p + "=" * (-len(p) % 4)).decode()
        good = hmac.new(_secret(), payload.encode(), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(sig, good):
            return None
        uid, exp = payload.rsplit(".", 1)
        return uid if int(exp) >= time.time() else None
    except Exception:
        return None
