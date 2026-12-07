# Trợ lý mua sắm doanh nghiệp (Đề 04) — Procurement Compliance Copilot

MVP chạy cục bộ: nhận yêu cầu mua sắm → **LLM trích xuất báo giá** (PDF/CSV/JSON/text) theo schema → **rule engine** kiểm tra policy/ngân sách →
**scorecard** có thể tái lập → **đề xuất tiếng Việt có dẫn nguồn** → người mua chọn vendor → **người có thẩm quyền phê duyệt** → tạo đúng **một** PR mô phỏng. Mọi bước có audit + trace.

> Nguyên tắc: *LLM hiểu & diễn giải; backend quyết định & kiểm soát; con người chịu trách nhiệm.* AI không có đường nào tự chọn vendor hay tự duyệt.

## Chạy nhanh (Python 3.10+, đã thử trên Windows + VS Code)
```bash
python -m pip install -r requirements.txt   # pypdf (+ reportlab chỉ để seed tạo PDF demo)
copy .env.example .env                      # Mac/Linux: cp .env.example .env  -> rồi điền LLM_API_KEY
python list_models.py                       # (Groq) liệt kê model khoá của bạn dùng được -> chép vào LLM_MODEL
python -m app.server                        # mở http://127.0.0.1:8000
```
Dữ liệu demo tự nạp lần chạy đầu (hoặc `python -m app.seed --reset`). Lõi + API chỉ dùng thư viện chuẩn Python; `server.py` là lớp HTTP mỏng nên đổi sang FastAPI được.

**Lưu ý khi cấu hình `.env`:** file phải tên đúng `.env` (không phải `.env.example`), nằm cạnh thư mục `app`; mỗi dòng chỉ `KEY=giá_trị`, không chú thích cùng dòng; sửa xong phải khởi động lại server. Dải ở góc trên phải của giao diện phải hiện màu xanh kèm tên model.

**LLM thật:** Groq (khoá miễn phí tại console.groq.com, `LLM_BASE_URL=https://api.groq.com/openai/v1`), OpenAI, hoặc Ollama (xem `.env.example`). Mọi nhà cung cấp tương thích chuẩn OpenAI đều dùng được. Mỗi yêu cầu gọi API gửi kèm User-Agent vì Groq (Cloudflare) chặn lời gọi không có tên trình duyệt (lỗi 403 mã 1010).
**Giới hạn lượt (HTTP 429):** client tự chờ theo `Retry-After`/"try again in Xs" của nhà cung cấp rồi thử lại (tối đa 5 lần). Gói miễn phí của Groq giới hạn token/phút khá thấp nên chạy chậm là bình thường; chạy đánh giá có thể dùng `--sleep 10` hoặc `--only <ID>` để chạy từng ca.
**Chế độ giả lập** (`LLM_PROVIDER=mock`) chỉ dùng cho test; UI hiển thị nhãn vàng "LLM GIẢ LẬP" và mọi trace ghi `llm_mode=mock`. **Demo nộp bài phải chạy LLM thật.**

## Tài khoản demo (mật khẩu `demo123`)
| Tài khoản | Vai trò | Ghi chú |
|---|---|---|
| an.requester, binh.requester | Người yêu cầu | chỉ thấy hồ sơ của mình |
| chi.buyer, dung.buyer | Chuyên viên mua sắm | thấy mọi hồ sơ, chạy agent, chọn vendor, trình duyệt |
| hung.approver | Người duyệt | hạn mức 300 triệu; là người đề nghị của REQ-011 (thử tự duyệt) |
| lan.approver | Người duyệt | hạn mức 2 tỷ |

## Luồng demo chính (khớp đề)
1. `chi.buyer` mở **REQ-001** (3 báo giá là **PDF thật**, chưa trích xuất) → **Chạy AI agent**: LLM trích xuất 3 PDF, policy, scorecard, tra cứu điều khoản (RAG), viết đề xuất.
   Kịch bản A: Q-002 rẻ nhất nhưng giao 45 ngày → xếp hạng thấp; hạng 1 là Q-003.
2. **REQ-002**: một báo giá thiếu bảo hành → agent dừng `need_info` → buyer bổ sung trong tab *Báo giá & policy* → chạy lại → có scorecard.
3. **REQ-003** (ngân sách 15 triệu thấp hơn mọi báo giá → bị chặn POL-01): đăng nhập `binh.requester` (người yêu cầu của hồ sơ) → **Sửa ngân sách** (vd. 40.000.000) → `chi.buyer` chạy lại agent → có scorecard. Chỉ người yêu cầu của đúng hồ sơ được sửa (buyer/người khác bị 403); mọi sửa đổi được audit và vô hiệu approval cũ.
4. **REQ-004** (chỉ 2 báo giá, cần 3 → POL-02): buyer **Thêm báo giá** thứ 3 bằng cách dán văn bản hoặc tải PDF → chạy agent: LLM trích xuất báo giá mới.
5. Buyer **Chọn vendor** (chọn khác hạng 1 phải ghi lý do) → **Trình duyệt**.
6. `hung.approver` duyệt REQ-001 → bị chặn **POL-05** (vượt hạn mức 300 triệu). `lan.approver` duyệt → tạo đúng một **PR**; bấm "Tạo PR" lặp lại không tạo thêm.
7. Ca bảo mật/lỗi: `an` mở hồ sơ không phải của an bị 403; REQ-008 chứa chỉ dẫn độc hại trong báo giá bị gắn cờ và bỏ qua; REQ-006/007/009 minh hoạ báo giá hết hạn, vendor bị khoá, tổng mâu thuẫn.

## API chính
`POST /api/login` · `GET/POST /api/requests` · `GET/PATCH /api/requests/<id>` (PATCH: người yêu cầu sửa ngân sách/số lượng/hạn giao) · `POST /api/requests/<id>/quotes` · `PATCH /api/quotes/<id>` · `POST /api/requests/<id>/agent/run` · `/select` · `/submit` · `/decision` · `/create-pr` · `GET /audit` `/traces` `/search?q=`

## Kiến trúc
```
Web UI (static/index.html) ── HTTP/JSON ── server.py (token→user từ DB, rate limit)
                                              │
        workflow.py  state machine + RBAC + approval gate + PR idempotent
        agent.py     harness: precondition cứng, MAX_STEPS, checkpoint/resume, trace, fallback
        tools.py     7 tool, validate tham số + quyền tại tool
        extract.py   LLM structured output → validate/repair(≤2) → kiểm chứng căn cứ → chuẩn hoá
        policy.py    8 rule POL-01..08 (deterministic)     scorecard.py  công thức công bố
        rag.py       chunk → lọc quyền trước → BM25 (+embedding tùy chọn, RRF)
        llm.py       client tương thích OpenAI / Ollama; MockLLM (chỉ test)
        db.py        SQLite: users, vendors, requests, quotes, policies, scorecards, approvals,
                     purchase_requisitions, chunks, audit_log, agent_traces, checkpoints
```
Trạng thái: `draft → policy_review → sourcing → pending_approval → approved|rejected → pr_created` (+ `need_info`).

### Vai trò của LLM (và những gì LLM *không* làm)
- **Làm:** trích xuất báo giá thành JSON; lập kế hoạch tra cứu điều khoản (≤3 truy vấn); viết đề xuất tiếng Việt.
- **Không làm:** tính điểm, kiểm tra policy, chọn người thắng, đổi trạng thái, duyệt, tạo PR.
- **Kiểm soát đầu ra LLM:** validate schema (sai → yêu cầu sửa tối đa 2 lần → `extraction_failed`, không bịa dữ liệu); mọi con số trích ra phải xuất hiện trong văn bản nguồn; đề xuất phải trùng hạng 1, `ref` phải có căn cứ, mọi con số phải có trong dữ liệu — sai thì dùng **mẫu dự phòng** (ghi rõ `template_fallback`).

### Công thức scorecard (công bố trước khi chạy)
Điểm = 100 × Σ(trọng số × điểm tiêu chí). Trọng số: chi phí 35%, giao hàng 20%, bảo hành 15%, thanh toán 15%, rủi ro vendor 15%.
Chi phí/giao hàng: min–max đảo chiều; bảo hành/thanh toán: giá trị ÷ lớn nhất; rủi ro: 1 − risk_score. Làm tròn 2 chữ số half-up **sau khi cộng**. Tổng chi phí = (đơn giá × SL × (1+VAT nếu chưa gồm) + phí giao) × tỷ giá giả lập (ngày tham chiếu 2026-10-01).

### Kiểm soát bảo mật
Token ký HMAC → user/role đọc từ DB (bỏ qua `role`/`user_id` client gửi) · RBAC + lọc hồ sơ theo owner ở backend **và** ở từng tool · POL-05 hạn mức, POL-06 tách nhiệm vụ · `payload_hash`: đổi vendor/giá sau trình duyệt làm approval mất hiệu lực · PR idempotent (`pr:<approval_id>` + UNIQUE) · nội dung báo giá là dữ liệu không tin cậy (phát hiện injection, gắn cờ, bỏ qua; policy là code) · trace che email/SĐT/secret · rate limit login/agent/ingest · secret không nằm trong mã nguồn.

## Đánh giá (40 tình huống: 30 chức năng / 5 bảo mật / 5 lỗi; 10 tuning + 30 test độc lập)
```bash
python -m eval.build_cases                       # (đã chạy) sinh fixtures + kỳ vọng đóng băng từ bản tham chiếu độc lập
python -m eval.run_eval --baseline               # chạy theo LLM trong .env (tự nghỉ 4s giữa các ca, đổi bằng --sleep); ghi eval/results/{results.csv,results.json,summary.json}
LLM_PROVIDER=mock python -m eval.run_eval        # chỉ kiểm tra logic (KHÔNG đo chất lượng LLM)
python -m unittest discover -s tests -v          # unit test
```
`eval/cases.json` có ID, loại ca, input, expected, nguồn chuẩn, split, pass/fail (sau khi chạy). Scorecard kỳ vọng tính bằng `eval/reference_scorecard.py` (phân số chính xác, cài đặt độc lập với `app/scorecard.py`).
Quy ước: **không chỉnh cấu hình/prompt sau khi xem kết quả 30 ca test.** Số liệu chạy thật (LLM thật) phải do nhóm chạy và điền vào báo cáo; file này không chứa số liệu giả.

## Giới hạn đã biết
- Bộ test tự động (9+ unit test, 40 ca eval) chạy bằng LLM giả lập nên chỉ xác nhận logic. Luồng LLM thật đã được chạy thủ công qua giao diện (Groq, `openai/gpt-oss-120b`); **hãy chạy `python -m eval.run_eval --baseline` với LLM thật trước khi nộp** và xem các ca EXT-*, có thể cần chỉnh prompt trên 10 ca tuning.
- PDF phải có lớp text (không OCR). Tỷ giá, giá, vendor đều là dữ liệu tổng hợp.
- RAG mặc định là BM25 từ khoá (không dấu/có dấu đều khớp); hybrid embedding bật bằng `EMBED_MODEL` (chưa kiểm thử với provider thật). GraphRAG/multi-agent **chưa** cài đặt (phần mở rộng tự chọn).
- Điều phối agent là state machine tự viết (không dùng LangGraph); lớp HTTP là `http.server` (phù hợp demo, không dành cho production).
- Tên model của Groq đổi thường xuyên (dùng `list_models.py`); gói miễn phí có giới hạn lượt/phút (lỗi 429: chờ rồi thử lại).
- Không huỷ được PR đã tạo (ngoài phạm vi MVP).

## Kế thừa vs tự xây (điền theo nhóm)
| Hạng mục | Kế thừa từ khoá học | Tự xây dựng | Người phụ trách |
|---|---|---|---|
| [..] | [..] | [..] | [..] |
