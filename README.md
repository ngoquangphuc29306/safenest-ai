# SAFENEST AI 🏠🤖

> Checkpoint Backend MVP local 2026-10-29: [kiểm toán/trạng thái](docs/backend/MVP_IMPLEMENTATION.md)
> và [bàn giao Frontend/AI](docs/backend/MVP_FRONTEND_AI_HANDOFF.md). Code tiếp nối nằm trên
> `feat/backend-mvp-completion-dev` nền dev `4019ddb`; review/verification/media mặc định tắt,
> exact DTO/policies còn chờ duyệt. Chưa nghiệm thu MVP/cloud hoặc có CI cho code chưa commit.

> Nền tảng tìm trọ xác thực và hỗ trợ sinh viên rà soát hợp đồng thuê phòng trọ thông minh ứng dụng Trí tuệ Nhân tạo (AI).

[![Backend CI](https://github.com/ngoquangphuc29306/safenest-ai/actions/workflows/backend-ci.yml/badge.svg)](https://github.com/ngoquangphuc29306/safenest-ai/actions/workflows/backend-ci.yml)
[![Frontend CI](https://github.com/ngoquangphuc29306/safenest-ai/actions/workflows/frontend-ci.yml/badge.svg)](https://github.com/ngoquangphuc29306/safenest-ai/actions/workflows/frontend-ci.yml)

---

## 1. Giới thiệu dự án

**SAFENEST AI** là giải pháp công nghệ toàn diện giúp sinh viên tìm kiếm phòng trọ an toàn, minh bạch chi phí và tự động phát hiện các rủi ro pháp lý trong hợp đồng thuê nhà:
- **Xác thực phòng trọ & chủ nhà:** Kiểm duyệt tin đăng theo cơ chế phiên bản bất biến (immutable versioning), minh bạch các chi phí điện, nước, cọc và phí dịch vụ.
- **Rà soát hợp đồng thông minh (Hybrid AI Pipeline):**
  - Trích xuất văn bản từ PDF có embedded text bằng `PyMuPDF`; PDF scan/thiếu text và ảnh JPEG/PNG dùng Gemini Vision qua adapter server-side. Model Gemini được cấu hình bằng biến môi trường, không hardcode trong mã nguồn.
  - Tìm kiếm và trích dẫn điều khoản luật liên quan (Bộ luật Dân sự, Luật Nhà ở) bằng mô hình `bkai-foundation-models/vietnamese-bi-encoder` (768 chiều), lưu trên PostgreSQL + pgvector của Supabase.
  - Phân tích rủi ro, bóc tách điều khoản bất lợi và xuất báo cáo khuyến nghị JSON bằng model Gemini được cấu hình cho môi trường triển khai.
- **Bảo mật & Quyền riêng tư:** Lưu trữ hợp đồng trong Private Storage, hỗ trợ quy trình thu hồi sự đồng ý và xóa toàn bộ dữ liệu gốc/phái sinh (Right to be Forgotten).

---

## 2. Công nghệ sử dụng

- **Backend:** Python 3.12 (64-bit), [FastAPI](https://fastapi.tiangolo.com/), [Pydantic v2](https://docs.pydantic.dev/), [Uvicorn](https://www.uvicorn.org/).
- **AI & Document Processing:**
  - **PDF Text Extraction:** [PyMuPDF](https://pymupdf.readthedocs.io/)
  - **OCR / Document Understanding:** [Google Gemini API](https://ai.google.dev/), chỉ gọi từ backend qua `google-genai`
  - **Semantic Retrieval (Embedding):** `bkai-foundation-models/vietnamese-bi-encoder`, 768 chiều. Khi dùng trực tiếp Sentence-Transformers phải tách từ tiếng Việt trước khi encode; corpus và truy vấn phải dùng cùng pipeline đã version hóa.
  - **LLM Reasoning & Output Validation:** Google Gemini API; model ID do môi trường triển khai chọn và phải được xác minh trước khi phát hành.
- **Frontend:** React 19, TypeScript, [Vite](https://vitejs.dev/), Vanilla CSS.
- **Cơ sở dữ liệu & Dịch vụ:** [Supabase](https://supabase.com/) (PostgreSQL + RLS, Supabase Auth, Supabase Storage).
- **Kiểm thử & CI/CD:** Pytest, Ruff, ESLint, GitHub Actions.

Model BKAI 768/pgvector đã được người dùng chốt; schema/pipeline rollout tại
[LEGAL_VECTOR_STORAGE.md](docs/backend/LEGAL_VECTOR_STORAGE.md) vẫn DRAFT và cần decision ID
riêng vì D-16 hiện trên dev dành OCR (khác lịch sử embedding trong AGENTS). Quyết định OCR là Gemini Vision
kết hợp PyMuPDF theo [D-16](docs/architecture/DECISION_LOG.md#d-16--gemini-vision-as-the-mvp-ocr-provider).
Tên `dek21` từng có trong README chưa xác định được model/revision gốc; không coi đây là alias của BKAI.
Thiết kế ba bảng vector và migration **nháp, chỉ đã thử trên scratch local, chưa triển khai cloud**
tại [LEGAL_VECTOR_STORAGE.md](docs/backend/LEGAL_VECTOR_STORAGE.md). Người dùng xác nhận smoke test
PostgreSQL 17.11 + pgvector 0.8.2 đạt; chi tiết nguồn bằng chứng được ghi riêng trong tài liệu.

---

## 3. Cấu trúc thư mục Monorepo

```text
safenest-ai/
├── .github/                 # GitHub Actions Workflows & PR Template
│   ├── workflows/
│   │   ├── backend-ci.yml   # CI cho Backend (Python 3.12, pip check, pytest)
│   │   └── frontend-ci.yml  # CI cho Frontend (Node 20, ESLint)
│   └── pull_request_template.md
├── backend/                 # Backend API Service (FastAPI)
│   ├── app/
│   │   ├── api/             # API routes & dependencies (v1)
│   │   ├── core/            # Config, security, logging, custom exceptions
│   │   ├── integrations/    # Tích hợp Supabase & AI Services
│   │   ├── models/          # Domain / DB models
│   │   ├── repositories/    # Data Access Layer
│   │   ├── schemas/         # Pydantic Schemas (Request/Response)
│   │   ├── services/        # Nghiệp vụ xử lý chính
│   │   ├── tests/           # Unit & Integration tests
│   │   ├── workers/         # Background tasks & Async processing
│   │   └── main.py          # FastAPI Application Entrypoint
│   ├── requirements.txt     # Runtime dependencies
│   ├── requirements-dev.txt # Dev & testing dependencies
│   ├── pyproject.toml       # Cấu hình Pytest & Ruff
│   └── .env.example         # Mẫu biến môi trường backend
├── frontend/                # Frontend Web Application (React + Vite)
│   ├── src/                 # Components, pages, hooks, services,...
│   ├── package.json
│   ├── tsconfig.json
│   └── .env.example         # Mẫu biến môi trường frontend
├── docs/                    # Hệ thống tài liệu kỹ thuật & nghiệp vụ chi tiết
│   ├── ai/                  # AI Interface Contract
│   ├── api/                 # API Contract & Frontend Integration
│   ├── architecture/        # Database Schema, System Architecture, Decision Log
│   ├── backend/             # Backend Developer Guide
│   ├── frontend/            # Frontend Developer Guide
│   ├── product/             # PRD, Business Rules, User Flows
│   ├── qa/                  # Acceptance Criteria
│   └── security/            # Data Retention Policy
├── .env.example             # Biến môi trường mẫu toàn dự án
├── .gitignore
└── README.md
```

---

## 4. Yêu cầu hệ thống (Prerequisites)

- **Hệ điều hành:** Windows 10/11 64-bit, macOS hoặc Linux.
- **Python:** **Python 3.12.x (64-bit)** *(khuyến nghị Python 3.12.10)*.
- **Node.js:** **Node.js 20.x LTS** trở lên (kèm `npm`).
- **Git:** 2.40 trở lên.

---

## 5. Hướng dẫn thiết lập & Chạy cục bộ (Local Setup)

### 5.1. Thiết lập Backend

1. Di chuyển vào thư mục `backend`:
   ```bash
   cd backend
   ```

2. Tạo môi trường ảo với Python 3.12:
   - **Windows (PowerShell):**
     ```powershell
     py -3.12 -m venv .venv
     # Hoặc chỉ định rõ đường dẫn nếu có nhiều phiên bản Python:
     # & "C:\Users\<user>\AppData\Local\Programs\Python\Python312\python.exe" -m venv .venv
     ```
   - **Linux / macOS:**
     ```bash
     python3.12 -m venv .venv
     ```

3. Kích hoạt môi trường ảo:
   - **Windows (PowerShell):**
     ```powershell
     .\.venv\Scripts\Activate.ps1
     ```
   - **Linux / macOS:**
     ```bash
     source .venv/bin/activate
     ```

4. Cài đặt các gói thư viện:
   ```bash
   python -m pip install --upgrade pip
   pip install -r requirements.txt
   pip install -r requirements-dev.txt
   ```

5. Kiểm tra tính toàn vẹn của dependency:
   ```bash
   python -m pip check
   ```

6. Cấu hình biến môi trường:
   ```bash
   cp .env.example .env
   # Mở file .env để điền các khóa cấu hình cục bộ (Supabase, Gemini API,...)
   ```

7. Khởi chạy máy chủ API:
   ```bash
   uvicorn app.main:app --reload --host 127.0.0.1 --port 8000 --no-proxy-headers
   ```
   - **API Endpoint:** [http://127.0.0.1:8000](http://127.0.0.1:8000)
   - **Health Check:** [http://127.0.0.1:8000/health](http://127.0.0.1:8000/health)
   - **Swagger UI Docs:** [http://127.0.0.1:8000/docs](http://127.0.0.1:8000/docs)

   API đọc danh sách/chi tiết phòng và cách thử bằng Swagger:
   [ROOMS_API.md](docs/backend/ROOMS_API.md). Chi tiết query/response là đề xuất chờ nhóm thống nhất.

   API upload hợp đồng private, migration 0002 và kết quả thử dev do người dùng xác nhận:
   [CONTRACT_UPLOAD.md](docs/backend/CONTRACT_UPLOAD.md). Đã thử JPEG (201), thiếu token (401)
   và văn bản giả PDF (415); giới hạn còn lại được ghi trong tài liệu.

   Rate limit upload cho dev **một process**, cấu hình và cách thử 429 không tạo hợp đồng:
   [RATE_LIMIT.md](docs/backend/RATE_LIMIT.md). Restart/reload reset quota;
   không dùng bộ đếm riêng từng process cho deployment nhiều worker/instance.

---

### 5.2. Thiết lập Frontend

1. Di chuyển vào thư mục `frontend`:
   ```bash
   cd frontend
   ```

2. Cấu hình biến môi trường:
   ```bash
   cp .env.example .env
   ```

3. Cài đặt packages:
   ```bash
   npm install
   ```

4. Khởi chạy máy chủ phát triển:
   ```bash
   npm run dev
   ```
   - Truy cập ứng dụng tại: [http://localhost:5173](http://localhost:5173)

---

## 6. Kiểm thử & Đảm bảo chất lượng (Quality Assurance)

- **Backend kiểm tra dependency:**
  ```bash
  python -m pip check
  ```
- **Backend chạy linter (Ruff):**
  ```bash
  ruff check app
  ```
- **Backend chạy kiểm thử tự động (Pytest):**
  ```bash
  pytest
  ```
- **Frontend kiểm tra cú pháp (ESLint):**
  ```bash
  npm run lint
  ```

---

## 7. Quy trình làm việc nhóm (Contributing & Git Workflow)

1. **Quy tắc tạo nhánh (Branching Policy):**
   - Tạo nhánh công việc mới từ `dev`; không push hoặc commit trực tiếp vào `dev`/`main`.
   - Với tác vụ đang dở, giữ nhánh được chỉ định; không chuyển các thay đổi local sang nhánh khác.
   - Đặt tên nhánh theo cấu trúc:
     - Tính năng mới: `feature/<ten-tinh-nang>` (ví dụ: `feature/contract-review-worker`)
     - Sửa lỗi: `fix/<ten-loi>` (ví dụ: `fix/cors-configuration`)
     - Tài liệu: `docs/<ten-tai-lieu>`
2. **Quy định Pull Request:**
   - Tạo PR phát triển vào nhánh `dev` và điền đầy đủ mẫu `.github/pull_request_template.md`.
   - Backend CI kiểm tra PR vào `dev`/`main` khi thay đổi backend/workflow và không che lỗi pytest.
     Frontend CI vẫn chỉ nhắm `main`. Backend CI tại `40c79d4` đã thành công thực tế,
     gồm Ruff và pytest ([run 40451128092](https://github.com/ngoquangphuc29306/safenest-ai/actions/runs/40451128092));
     kiểm tra lại theo SHA của PR khi có commit mới, không suy ra Frontend CI hoặc kết quả từ local.
   - Đảm bảo toàn bộ kiểm tra trong GitHub Actions CI (Backend CI & Frontend CI) đều xanh (passed).
   - Cần ít nhất 1 thành viên review và phê duyệt trước khi merge.
3. **Bảo mật thông tin:**
   - **Tuyệt đối không commit file `.env` hoặc API keys thật lên Git.**

---

## 8. Danh mục tài liệu kỹ thuật chi tiết

Các thành viên cần đọc kỹ tài liệu trong thư mục [`docs/`](docs/) trước khi thực hiện nhiệm vụ:

| Nhóm tài liệu | File | Nội dung chính |
|:---|:---|:---|
| **API & Tích hợp** | [API_CONTRACT.md](docs/api/API_CONTRACT.md) | Đặc tả toàn bộ API endpoints, request/response, validation & error codes |
| | [FRONTEND_API_INTEGRATION.md](docs/api/FRONTEND_API_INTEGRATION.md) | Hướng dẫn frontend tích hợp API, quản lý token & xử lý lỗi |
| **Kiến trúc & CSDL** | [DATABASE.md](docs/architecture/DATABASE.md) | Thiết kế bảng CSDL, quan hệ, enums, trigger & chính sách RLS |
| | [DECISION_LOG.md](docs/architecture/DECISION_LOG.md) | Quyết định kiến trúc chuẩn mực (Source of truth) |
| | [SYSTEM_ARCHITECTURE.md](docs/architecture/SYSTEM_ARCHITECTURE.md) | Sơ đồ kiến trúc tổng thể, luồng dữ liệu & hạ tầng |
| **Hướng dẫn phát triển** | [BACKEND_GUIDE.md](docs/backend/BACKEND_GUIDE.md) | Quy chuẩn thiết kế tầng backend, bảo mật & bất đồng bộ |
| | [FRONTEND_GUIDE.md](docs/frontend/FRONTEND_GUIDE.md) | Quy chuẩn giao diện, state management & component hierarchy |
| **Trí tuệ nhân tạo** | [AI_PIPELINE.md](docs/ai/AI_PIPELINE.md) | Luồng extraction, RAG và review; nêu rõ phần Stage 1 đã có implementation nội bộ |
| | [AI_INTERFACE_CONTRACT.md](docs/ai/AI_INTERFACE_CONTRACT.md) | Chuẩn giao tiếp AI Worker, output/schema và ranh giới tin cậy |
| **Sản phẩm & Nghiệp vụ** | [PRD.md](docs/product/PRD.md) | Yêu cầu sản phẩm, chân dung người dùng & phạm vi MVP |
| | [BUSINESS_RULES.md](docs/product/BUSINESS_RULES.md) | Quy tắc nghiệp vụ duyệt phòng, cọc, vai trò & khiếu nại |
| | [USER_FLOWS.md](docs/product/USER_FLOWS.md) | Luồng trải nghiệm người dùng chi tiết |
| **Đảm bảo chất lượng** | [ACCEPTANCE_CRITERIA.md](docs/qa/ACCEPTANCE_CRITERIA.md) | Tiêu chí nghiệm thu chức năng |
| **Bảo mật** | [DATA_RETENTION.md](docs/security/DATA_RETENTION.md) | Chính sách lưu trữ, ẩn danh & quy trình xóa dữ liệu hợp đồng |
