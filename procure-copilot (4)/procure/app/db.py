"""SQLite: schema, truy vấn tiện ích, audit log, che dữ liệu nhạy cảm trong trace."""
import json
import re
import sqlite3
import datetime as dt

from . import config

SCHEMA = """
CREATE TABLE IF NOT EXISTS users(
  id TEXT PRIMARY KEY, username TEXT UNIQUE NOT NULL, name TEXT NOT NULL,
  role TEXT NOT NULL CHECK(role IN ('requester','buyer','approver')),
  dept TEXT, approval_limit_vnd INTEGER DEFAULT 0, pw_hash TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS vendors(
  id TEXT PRIMARY KEY, name TEXT NOT NULL, categories TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'active', risk_score REAL NOT NULL DEFAULT 0.2, notes TEXT);
CREATE TABLE IF NOT EXISTS requests(
  id TEXT PRIMARY KEY, requester_id TEXT NOT NULL REFERENCES users(id),
  title TEXT NOT NULL, category TEXT NOT NULL, quantity INTEGER NOT NULL,
  budget_vnd INTEGER NOT NULL, max_delivery_days INTEGER NOT NULL,
  status TEXT NOT NULL DEFAULT 'draft', status_reason TEXT,
  version INTEGER NOT NULL DEFAULT 1, selected_quote_id TEXT, submitted_by TEXT,
  override_note TEXT, recommendation_json TEXT, created_at TEXT, updated_at TEXT);
CREATE TABLE IF NOT EXISTS quotes(
  id TEXT PRIMARY KEY, request_id TEXT NOT NULL REFERENCES requests(id),
  vendor_id TEXT NOT NULL REFERENCES vendors(id),
  status TEXT NOT NULL DEFAULT 'raw',
  source_type TEXT, source_file TEXT, raw_text TEXT,
  data_json TEXT, missing_json TEXT, flags_json TEXT,
  version INTEGER NOT NULL DEFAULT 1, created_by TEXT, created_at TEXT, updated_at TEXT);
CREATE TABLE IF NOT EXISTS policies(
  rule_id TEXT PRIMARY KEY, title TEXT, description TEXT, params_json TEXT, effective_from TEXT);
CREATE TABLE IF NOT EXISTS scorecards(
  id INTEGER PRIMARY KEY AUTOINCREMENT, request_id TEXT NOT NULL,
  inputs_hash TEXT NOT NULL, result_json TEXT NOT NULL, created_at TEXT);
CREATE TABLE IF NOT EXISTS approvals(
  id TEXT PRIMARY KEY, request_id TEXT NOT NULL, quote_id TEXT NOT NULL,
  payload_json TEXT NOT NULL, payload_hash TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'pending',
  submitted_by TEXT, decided_by TEXT, decided_at TEXT, comment TEXT, created_at TEXT);
CREATE TABLE IF NOT EXISTS purchase_requisitions(
  id TEXT PRIMARY KEY, request_id TEXT NOT NULL, approval_id TEXT NOT NULL UNIQUE,
  vendor_id TEXT NOT NULL, quote_id TEXT NOT NULL, total_vnd INTEGER NOT NULL,
  idempotency_key TEXT NOT NULL UNIQUE, created_at TEXT);
CREATE TABLE IF NOT EXISTS chunks(
  id INTEGER PRIMARY KEY AUTOINCREMENT, scope TEXT NOT NULL,
  request_id TEXT, quote_id TEXT, vendor_id TEXT, source TEXT, page INTEGER,
  section TEXT, text TEXT NOT NULL, embedding TEXT);
CREATE INDEX IF NOT EXISTS ix_chunks_req ON chunks(request_id, scope);
CREATE TABLE IF NOT EXISTS audit_log(
  id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT, actor TEXT, action TEXT,
  entity TEXT, entity_id TEXT, request_id TEXT, before_json TEXT, after_json TEXT);
CREATE TABLE IF NOT EXISTS agent_traces(
  id INTEGER PRIMARY KEY AUTOINCREMENT, request_id TEXT, run_id TEXT, step INTEGER,
  tool TEXT, args_json TEXT, result_json TEXT, ok INTEGER, error TEXT,
  tokens INTEGER DEFAULT 0, latency_ms INTEGER DEFAULT 0, llm_mode TEXT, ts TEXT);
CREATE TABLE IF NOT EXISTS checkpoints(
  id INTEGER PRIMARY KEY AUTOINCREMENT, request_id TEXT, run_id TEXT, step INTEGER,
  state_json TEXT, ts TEXT);
"""


def now():
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def connect(path=None):
    conn = sqlite3.connect(path or config.db_path(), check_same_thread=False, timeout=15)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("PRAGMA journal_mode=WAL")
    return conn


def init_db(conn):
    conn.executescript(SCHEMA)
    conn.commit()


def one(conn, sql, args=()):
    r = conn.execute(sql, args).fetchone()
    return dict(r) if r else None


def many(conn, sql, args=()):
    return [dict(r) for r in conn.execute(sql, args).fetchall()]


def jdump(o):
    return json.dumps(o, ensure_ascii=False, sort_keys=True, default=str)


def audit(conn, actor, action, entity, entity_id, before=None, after=None, request_id=None):
    conn.execute(
        "INSERT INTO audit_log(ts,actor,action,entity,entity_id,request_id,before_json,after_json)"
        " VALUES(?,?,?,?,?,?,?,?)",
        (now(), actor, action, entity, entity_id, request_id,
         jdump(before) if before is not None else None,
         jdump(after) if after is not None else None))


_PII = [
    (re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+"), "[EMAIL]"),
    (re.compile(r"(?<!\d)(?:\+?84|0)\d{9,10}(?!\d)"), "[PHONE]"),
    (re.compile(r"\b(?:sk|key|tok)[-_][A-Za-z0-9_-]{12,}\b"), "[SECRET]"),
    (re.compile(r"(?i)(password|mật khẩu|api[_ -]?key)\s*[:=]\s*\S+"), r"\1=[REDACTED]"),
]


def redact(obj, limit=2000):
    s = obj if isinstance(obj, str) else jdump(obj)
    for rx, rep in _PII:
        s = rx.sub(rep, s)
    return s[:limit]
