"""RAG cho điều khoản báo giá + tài liệu policy: chunk -> (embedding tùy chọn) -> lọc quyền theo metadata TRƯỚC -> BM25/hybrid."""
import json
import math
import re
import unicodedata

from . import db


def fold(s):
    s = unicodedata.normalize("NFD", s.lower().replace("đ", "d"))
    return "".join(c for c in s if unicodedata.category(c) != "Mn")


def tokenize(s):
    return re.findall(r"\w+", fold(s))


def chunk_text(text, max_chars=500):
    """Chia theo dòng/điều khoản, gộp tới max_chars. Trả [(page, section, text)]."""
    out = []
    for pno, page in enumerate(text.split("\f"), start=1):
        buf, sect = [], None
        def flush():
            nonlocal buf, sect
            if buf:
                out.append((pno, sect or buf[0].split(":")[0][:60], "\n".join(buf)))
            buf, sect = [], None
        for line in [l.strip() for l in page.splitlines() if l.strip()]:
            is_head = bool(re.match(r"(?i)^(điều|mục|#|\d+[.)])", line))
            if buf and (is_head or sum(len(x) for x in buf) + len(line) > max_chars):
                flush()
            if sect is None and is_head:
                sect = line[:60]
            buf.append(line)
        flush()
    return out


def index_quote(conn, quote_id, embedder=None):
    q = db.one(conn, "SELECT * FROM quotes WHERE id=?", (quote_id,))
    conn.execute("DELETE FROM chunks WHERE quote_id=?", (quote_id,))
    if not q or not q["raw_text"]:
        return 0
    parts = chunk_text(q["raw_text"])
    vecs = embedder.embed([p[2] for p in parts]) if embedder and parts else None
    src = q["source_file"] or f"quote:{quote_id}"
    for i, (page, sect, txt) in enumerate(parts):
        conn.execute(
            "INSERT INTO chunks(scope,request_id,quote_id,vendor_id,source,page,section,text,embedding)"
            " VALUES('quote',?,?,?,?,?,?,?,?)",
            (q["request_id"], quote_id, q["vendor_id"], src, page, sect, txt,
             json.dumps(vecs[i]) if vecs else None))
    return len(parts)


def index_policy_doc(conn, name, text, embedder=None):
    conn.execute("DELETE FROM chunks WHERE scope='policy' AND source=?", (name,))
    parts = chunk_text(text, 600)
    vecs = embedder.embed([p[2] for p in parts]) if embedder and parts else None
    for i, (page, sect, txt) in enumerate(parts):
        conn.execute("INSERT INTO chunks(scope,source,page,section,text,embedding) VALUES('policy',?,?,?,?,?)",
                     (name, page, sect, txt, json.dumps(vecs[i]) if vecs else None))
    return len(parts)


def _bm25(query_toks, docs, k1=1.5, b=0.75):
    n = len(docs)
    if n == 0:
        return []
    toks = [tokenize(d["text"] + " " + (d.get("section") or "")) for d in docs]
    avg = sum(len(t) for t in toks) / n or 1
    df = {}
    for t in toks:
        for w in set(t):
            df[w] = df.get(w, 0) + 1
    scores = []
    for t in toks:
        s = 0.0
        for w in set(query_toks):
            f = t.count(w)
            if f:
                idf = math.log(1 + (n - df[w] + 0.5) / (df[w] + 0.5))
                s += idf * f * (k1 + 1) / (f + k1 * (1 - b + b * len(t) / avg))
        scores.append(s)
    return scores


def _cos(a, b):
    na = math.sqrt(sum(x * x for x in a)); nb = math.sqrt(sum(x * x for x in b))
    return sum(x * y for x, y in zip(a, b)) / (na * nb) if na and nb else 0.0


def search(conn, request_id, query, k=5, embedder=None):
    """Quyền truy cập do tầng gọi (tools) kiểm tra; ở đây chỉ lấy chunk của ĐÚNG request + policy chung."""
    docs = db.many(conn, "SELECT * FROM chunks WHERE (scope='quote' AND request_id=?) OR scope='policy'", (request_id,))
    if not docs:
        return []
    bm = _bm25(tokenize(query), docs)
    rank_bm = {i: r for r, i in enumerate(sorted(range(len(docs)), key=lambda i: -bm[i]))}
    final = {i: 1 / (60 + rank_bm[i]) for i in range(len(docs)) if bm[i] > 0}
    qv = embedder.embed([query]) if embedder else None
    if qv and any(d["embedding"] for d in docs):
        cs = {i: _cos(qv[0], json.loads(d["embedding"])) for i, d in enumerate(docs) if d["embedding"]}
        rank_v = {i: r for r, i in enumerate(sorted(cs, key=lambda i: -cs[i]))}
        for i, r in rank_v.items():
            final[i] = final.get(i, 0) + 1 / (60 + r)
    top = sorted(final, key=lambda i: -final[i])[:k]
    return [{"chunk_id": docs[i]["id"], "scope": docs[i]["scope"], "quote_id": docs[i]["quote_id"],
             "vendor_id": docs[i]["vendor_id"], "source": docs[i]["source"], "page": docs[i]["page"],
             "section": docs[i]["section"], "text": docs[i]["text"], "score": round(final[i], 5)} for i in top]
