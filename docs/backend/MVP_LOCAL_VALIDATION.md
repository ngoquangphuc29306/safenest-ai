# PostgreSQL MVP — lặp lại kiểm thử local an toàn

Đã có bước tiếp nối **full Auth/PostgREST/Storage HTTP** qua tool
`python -m scripts.test_local_mvp_http --run` từ backend; xem
[MVP_VALIDATION_STATUS](MVP_VALIDATION_STATUS.md). Tool tạo stack mới và dọn đúng stack đó,
không trỏ PostgREST của scratch sang validation DB. Lệnh SQL dưới đây vẫn là kiểm thử riêng.

Đây là SQL validation, **không phải deploy hoặc Supabase Auth/PostgREST/Storage end-to-end**.
Chỉ dùng Docker Linux engine local và đúng container scratch hiện có. Không link project,
không db push/reset, không dùng .env hoặc service-role key. Không tạo auth.users giả trên hosted.
Không chạy lại chuỗi migration trên validation r4 đã có schema; tạo DB mới cho mỗi vòng.

Chạy từ worktree chứa code mới, ví dụ `.worktrees/backend-mvp-dev`. Các lệnh sau **có ghi**
vào database validation mới; không ghi database `postgres` mà các service scratch đang dùng.
Không có lệnh xóa database đã tồn tại. Dừng nếu tên container/context hoặc schema không đúng.

```powershell
$context = 'desktop-linux'
$container = 'supabase_db_safenest-vector-scratch'
$endpoint = docker context inspect $context --format '{{.Endpoints.docker.Host}}'
if ($LASTEXITCODE -ne 0 -or $endpoint -ne 'npipe:////./pipe/dockerDesktopLinuxEngine') { throw 'Chỉ dùng Docker local đã xác minh' }
docker --context $context inspect $container --format '{{.Name}} {{.State.Running}} {{.Config.Image}}'
if ($LASTEXITCODE -ne 0) { throw 'Không thấy đúng container scratch' }

$validationDb = 'safenest_mvp_validation_' + [guid]::NewGuid().ToString('N')
docker --context $context exec $container createdb -U postgres --template template0 $validationDb
if ($LASTEXITCODE -ne 0) { throw 'Tạo database mới thất bại; không dùng database khác để thay thế' }

$OutputEncoding = [System.Text.UTF8Encoding]::new($false)
$files = @(
    'backend/migrations/tests/bootstrap_minimal_supabase.sql',
    'backend/migrations/0001_listing_foundation.sql',
    'backend/migrations/0002_contract_upload.sql',
    'backend/migrations/0003_contract_extractions.sql',
    'backend/migrations/0004_account_listing_api.sql',
    'backend/migrations/0005_contract_review_lifecycle.sql',
    'backend/migrations/0006_landlord_verification.sql',
    'backend/migrations/0007_listing_media_archive.sql',
    'backend/migrations/0008_bounded_listing_reads.sql',
    'backend/migrations/0009_upload_recovery.sql',
    'backend/migrations/tests/0001_listing_foundation_smoke.sql',
    'backend/migrations/tests/0004_account_listing_api_smoke.sql',
    'backend/migrations/tests/0005_contract_review_lifecycle_smoke.sql',
    'backend/migrations/tests/0006_landlord_verification_smoke.sql',
    'backend/migrations/tests/0007_listing_media_archive_smoke.sql',
    'backend/migrations/tests/0008_bounded_listing_reads_smoke.sql',
    'backend/migrations/tests/0009_upload_recovery_smoke.sql'
)
foreach ($file in $files) {
    if (-not (Test-Path -LiteralPath $file -PathType Leaf)) { throw "Không tìm thấy SQL: $file" }
    Get-Content -LiteralPath $file -Raw -Encoding UTF8 |
        docker --context $context exec -i $container psql -X -q -U postgres --dbname $validationDb --set ON_ERROR_STOP=1 --command "SET safenest.test_environment='disposable_local';" --file -
    if ($LASTEXITCODE -ne 0) { throw "SQL thất bại: $file; không chạy file tiếp theo" }
    Write-Output "PASS $file"
}
```

`disposable_local` là lời xác nhận của operator, không tự chứng minh máy chủ là local.
Docker named pipe + context/container kiểm tra bên trên mới giới hạn đường kết nối.
psql `ON_ERROR_STOP=1` và exit code bắt lỗi; không `|| true` hoặc tiếp tục khi lỗi.
Smoke guard cần owner session, DB mới sạch, không bỏ assertion khi guard từ chối.
Fixture SQL dùng `BEGIN`/`ROLLBACK`; khi psql lỗi và thoát, transaction chưa commit cũng rollback.
Migration DDL có COMMIT riêng nên vẫn tồn tại, chỉ fixture phải biến mất.

Kiểm tra **chỉ đọc** sau các smoke, không hiển thị dữ liệu người dùng:

```powershell
docker --context $context exec $container psql -X -At -U postgres --dbname $validationDb --set ON_ERROR_STOP=1 --command "SELECT 'auth='||(SELECT count(*) FROM auth.users)||', listings='||(SELECT count(*) FROM public.listings)||', contracts='||(SELECT count(*) FROM public.contracts)||', reviews='||(SELECT count(*) FROM public.contract_reviews)||', evidence='||(SELECT count(*) FROM public.verification_documents)||', media='||(SELECT count(*) FROM public.listing_media)||', audit='||(SELECT count(*) FROM public.audit_logs);"
if ($LASTEXITCODE -ne 0) { throw 'Post-check thất bại' }
```

Mọi count phải bằng 0. Smoke tự kiểm tra thêm rollback/probe roles. RLS row probe có SELECT
tạm trong transaction và NOBYPASSRLS; khác với ACL rejection của anon/authenticated/service_role.
Không mở rộng app grants để làm test đạt.

Tool nhiều session (có ghi fixture vào **clone mới**, sau đó xóa đúng clone do tool tạo):

```powershell
Push-Location backend
try {
    $env:PYTHON_DOTENV_DISABLED='1'
    .\.venv\Scripts\python.exe -m scripts.test_local_lifecycle_concurrency --database $validationDb --run
    if ($LASTEXITCODE -ne 0) { throw 'Concurrency test thất bại' }
} finally { Pop-Location }
```

Không gọi clone cleanup là rollback vì dữ liệu phải commit để session khác thấy.
Nếu tool báo clone cleanup lỗi, giữ tên clone do chính tool tạo và kiểm tra thủ công;
không chạy lệnh xóa theo wildcard hoặc xóa database nguồn.

Draft vector regression chỉ dành cho database mới ở trên sau xác nhận muốn thử DRAFT local:
thêm `backend/migrations/drafts/0003_legal_vector_corpus.sql` rồi
`backend/migrations/tests/0003_legal_vector_corpus_smoke.sql` bằng cùng vòng psql/exit check.
Không đưa draft vào deploy chain hoặc cloud; không bỏ guard extension/schema/fixture.

Kết quả thực tế 2026-10-29: r4 chạy chuỗi 0001–0008, smoke 0001/0004–0008 và vector draft/smoke
đạt; concurrency clone đã dọn sạch. Bootstrap Auth ở đây chỉ có id cho FK. Để thử HTTP thật,
cần full Supabase LOCAL riêng với Auth/PostgREST/Storage đúng DB; không trỏ API vào hosted
hoặc tưởng PostgREST đang dùng r4 chỉ vì docker psql truy cập r4 được.

Vòng hoàn thiện tiếp theo đã chạy **0001–0009** và smoke 0009 trên một stack full Supabase
disposable hoàn toàn mới; 19 SQL files và 70 assertion services/recovery đạt, stack đã dọn.
DB r4 cũ vẫn chỉ đến 0008; không dùng bảng file mới ở trên để chạy lại migration trên r4.
Tạo database validation mới nếu cần thử 0009 theo cách thủ công. Chi tiết:
[MVP_VALIDATION_STATUS](MVP_VALIDATION_STATUS.md), [recovery runbook](MVP_RECOVERY_RUNBOOK.md).

## Final integration audit 2026-10-29

Kết quả mới nhất: **548 pytest**, **70 assertion local**, OCR adapter + app-only restore và
OpenAPI audit. Xem [MVP_INTEGRATION_AUDIT](MVP_INTEGRATION_AUDIT.md) cho scope, bằng chứng,
legacy-mode guard và các blocker còn lại. Không suy ra Gemini/cloud/production đã đạt.
