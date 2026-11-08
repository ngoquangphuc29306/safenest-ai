# Hai bản sửa AI trust boundary — local, chờ review

Nền: `599588fedc7e5a09f48fcc4834c40576aa9c4a94`, nhánh
`feat/backend-mvp-completion-dev`. Chỉ xử lý F-01/F-02 trong báo cáo local
`BACKEND_INTEGRATION_READINESS_AUDIT_599588f.md` (untracked, không tự đưa vào commit).
Audit đó và `MVP_FULL_TASK_AUDIT.md` giữ nguyên như bằng chứng lịch sử.
Không thay schema D-15, HTTP contract, migration hoặc thuật toán OCR/provider.

## 1. Quote verification

Lỗi trước đây: exact substring + token boundaries vẫn cho `được hoàn cọc`
khớp với `Bên thuê không được hoàn cọc.`. Một lần khớp thuận lợi cũng che được
những lần xuất hiện khác có điều kiện/phủ định hoặc OCR uncertainty.

`review_quotes.py` dùng các lớp kiểm tra sau:

1. Giữ NFC/whitespace normalization để so khớp, không fuzzy-match và không sửa
   text người dùng thấy. Các guard số tiền/ngày/tên/token/dấu âm vẫn còn.
2. Quote phải bao phủ đầy đủ đơn vị câu nguồn, không cắt chủ thể, phủ định,
   thời hạn hoặc phần điều kiện trong câu. Dấu phẩy/colon không cắt ngữ cảnh;
   dấu chấm trong số/ngày hoặc tên viết tắt không mặc nhiên là hết câu.
3. Chấm phẩy trong văn xuôi và câu ngoại lệ/điều kiện tiếp nối được giữ cùng
   tiền đề. Chỉ các mục giá trị scalar độc lập mới tách bằng chấm phẩy.
   Dấu hỏi/cảm thán bị bỏ đi, ellipsis hoặc ký tự điều khiển không rõ nghĩa
   không đủ bằng chứng để xác minh.
4. Xem mọi lần khớp hợp lệ theo token trong trang được chỉ định. Nếu không chỉ
   định trang, xét mọi trang: không chọn lần khớp thuận lợi để bỏ qua occurrence
   bị thiếu ngữ cảnh hoặc nằm trên trang OCR uncertainty. Các câu đầy đủ giống
   nhau được phép; lựa chọn trang ổn định. Một substring nằm trong số dài hơn
   không phải occurrence đúng danh tính để phủ nhận lần khớp hoàn chỉnh khác.

Không đủ bằng chứng → `uncertain`, giữ quote gốc; không tự gán `unavailable`.
Quote đầy đủ giữ nguyên phủ định kép/ngoại lệ, không tự diễn giải lại hợp đồng.

Đây là bằng chứng literal và context coverage có phạm vi, không phải bộ suy
luận ngữ nghĩa toàn văn. OCR mất dấu câu có thể làm quote ngắn hợp lệ bị hạ về
uncertain; tham chiếu, định nghĩa xa và cách diễn đạt mới vẫn cần bộ đánh giá AI.
`verified` không xác nhận điều khoản hợp pháp hoặc kết luận của LLM là đúng.

## 2. Candidate → validated report

Lỗi trước đây: Pydantic chỉ kiểm hình dạng/độ dài; câu `Hợp đồng này chắc chắn
vô hiệu và người thuê chắc chắn thắng kiện.` đi nguyên vào report.

Luồng mới: **schema → narrative policy → trusted resolver/quote verification →
report schema → worker finish RPC**. Cả `build_report` trực tiếp và worker đều
qua cùng candidate admission. Policy chạy trước resolver, không sửa câu, bỏ
finding hoặc thay kết luận bằng nội dung không có bằng chứng.

`review_policy.py` không chỉ chặn một vài từ tuyệt đối: nó nhận diện nhóm mệnh
đề kết luận pháp lý/kết quả tranh chấp, yêu cầu risk/uncertainty/question frame
chi phối trực tiếp mệnh đề đó, tách phạm vi ở phối hợp/đối lập/nhân quả và chặn
cam kết kết quả. Vì vậy kết luận không có chữ `chắc chắn` vẫn có thể bị từ chối;
hedge ở câu trước hoặc nhánh khác không cấp quyền cho kết luận sau. Kiểm tra
thêm phủ định của chính uncertainty frame và cloaking bằng control characters.
Canonical text chỉ phục vụ phân tích policy, không thay payload được chấp nhận.

Kiểm tra document_summary, overall_summary, overall_limitations, finding title,
explanation, questions, actions và limitations. Raw quote và retrieval keywords
là các kênh dữ liệu riêng: source quote giữ nguyên và phải qua verifier; keyword
không trở thành citation có thẩm quyền. `[DEMO]` không miễn kiểm tra policy;
MOCK hiện có vẫn qua vì nó không tuyên bố đã phân tích pháp lý thật.

Candidate vi phạm dùng chung **tối đa một regeneration** với structural failure.
Hết budget: `failed / SCHEMA_VALIDATION_FAILED`, `report=null`, không lưu candidate.
Nếu schema hoặc policy sai lần đầu rồi resolver/pipeline sai sau regeneration,
đó vẫn là `PIPELINE_ERROR`, không mở budget mới hoặc đổ lỗi cho candidate.
Không thêm status/error code. Unreadable/degraded và null matrix giữ nguyên.

Policy là guard có thể kiểm thử cho tiếng Việt/Anh, không phải semantic model,
không bảo đảm phát hiện mọi paraphrase/obfuscation hay chứng minh lời nói đúng.
Nó có thể từ chối một cách diễn đạt hợp lệ chưa được grammar hỗ trợ; cần trả về
nhánh an toàn và mở rộng regression khi được review, không tự tắt policy để demo.
Chất lượng pháp lý, prompt injection và nguồn chứng cứ vẫn phải nghiệm thu trước
khi dùng AI thật/dữ liệu nhạy cảm. Không dùng disclaimer như giấy phép phát hành.
Không quét/sửa hoặc tự động tái xác minh report lịch sử đã lưu; nếu cần xử lý
những report đó, phải có chính sách và tác vụ dữ liệu được phê duyệt riêng.

Rà soát tiếp đã sửa thêm các lỗi trong chính guard: `VND.`/từ in hoa ngắn không
mặc nhiên là tên viết tắt; “valid PDF” được nhận diện theo ngữ cảnh kỹ thuật,
không miễn kiểm tra các kết luận pháp lý khác cùng câu; phủ nhận kết luận bằng
tiếng Anh được hỗ trợ; cam kết nối bằng “điều đó/that” vẫn thuộc phạm vi mệnh đề
pháp lý trước nó. Regression bao gồm cả nhận đúng và từ chối đúng các trường hợp này.

## 3. Regression và bằng chứng

- `test_quote_context.py`: không/chưa/không được, phủ định kép, điều kiện/ngoại
  lệ, tiền/ngày/thời hạn, câu lặp, page selection, OCR uncertainty; kiểm qua report
  assembly; giữ các positive controls và kiểm không viết lại quote.
- `test_review_policy.py`: mọi trường prose, implicit ruling không có từ tuyệt
  đối, hedge laundering, câu hỏi giả định sai, Unicode, safe questions/risk/factual
  descriptions, source quote khác authored advice, shared regeneration budget.
- `test_review_trust_worker.py`: fake DB/Storage chứng minh không có candidate
  không đạt trong finish/persist RPC; chỉ safe regeneration được lưu, quote bỏ
  phủ định chỉ lưu dưới nhãn uncertain, trusted failure vẫn là pipeline failure.

Targeted mới nhất: **200 passed, 0 failed, 0 skipped** (gồm các test report/bridge
hiện có). Full suite Windows Python3.12.10: **783 passed, 0 failed, 0 skipped,
1 warning, 1076.29s**. So với baseline675, có108 test case mới, trong3 module
regression mới. Warning cũ là Starlette/httpx TestClient deprecation.
Ruff, pip check, compile/import **151 Python files** và OpenAPI equality
**43 paths / 53 operations** đạt. Hash source/requirements được đối chiếu với
snapshot trước full suite, không có thay đổi trong lúc chạy. Các lần full run
bị ngắt/chưa có summary trước đó không được coi là PASS.
Không chạy SQL/services integration hoặc provider thật trong tác vụ này.
103 integration assertions/27 SQL files của checkpoint trước không được tính là
bằng chứng mới cho source chưa commit này. CI của PR hiện tại cũng chưa kiểm source mới.

Bằng chứng local được giữ trong thư mục ignored
`backend/tmp/ai-trust-boundary-fixes-599588f/`: targeted-final.xml,
full-final-pytest.xml/log, tested-inputs-final.json, boundary-probes-final.json
và các kiểm tra hash/static. Không stage thư mục này hoặc hai audit untracked.

Phạm vi file: `backend/app/services/review_reports.py` được sửa; thêm
`backend/app/services/review_quotes.py`, `backend/app/services/review_policy.py`,
`backend/app/tests/test_quote_context.py`, `backend/app/tests/test_review_policy.py`,
`backend/app/tests/test_review_trust_worker.py` và tài liệu này. Không sửa test cũ
để bỏ assertion, không thay dependency, provider/OCR, migrations hoặc Frontend.

## 4. Backlog chỉ khảo sát — cần duyệt riêng

| Mục | Khoảng trống hiện tại | Phương án/test/rollout để xin duyệt |
| --- | --- | --- |
| Provenance | AnalysisEvidence/finish report chưa giữ OCR/LLM/model/prompt/pipeline run identity bền vững | Đề xuất record nội bộ liên kết review/job/attempt, model revision/prompt/pipeline version và corpus; không raw text/prompt/token. Nếu dùng DB cần migration mới, có thể0014 sau khi phối hợp số thứ tự. Test hai run/config khác nhau, retry/regeneration, cleanup/restart, owner/ACL, deletion và rollback. Deploy schema được duyệt trước code ghi mới, xác định worker compatibility/backout; không tự sửa D-15 HTTP/report schema hoặc tạo SQL ở lượt này. |
| Trusted resolver | CLI worker vẫn default resolver rỗng; repository cosine chưa là full pipeline | AI/Backend chốt encoder, pinned corpus/pipeline/effective dates và resolver wiring. Test verified_active/draft/wrong corpus/article metadata, no fabricated IDs, dependency failure là pipeline error. Corpus draft cần rollout approval/số migration riêng; không mặc nhiên cần bảng trùng mới. |
| Tài liệu stale | API/AGENTS/AI prose và checkpoints còn cần reconciliation | Task docs riêng sau sign-off exact HTTP choices/D-16 ID; giữ lịch sử và ba tài liệu local được bảo vệ. Không đổi proposal thành approved vì code đã có. |
| Integration blockers | Real AI/corpus, FE consumer, reports scope, cost-unit, retention, multi-process quota/recovery, full backup, telemetry/performance còn mở | Theo owner/dependency/acceptance của readiness audit; không triển khai RAG/LLM/Frontend hoặc cloud để hoàn tất hai bản sửa này. |

Hai bản sửa hiện tại **không cần migration0014 hoặc thay đổi API**. Bảng trên chỉ
là phương án cho backlog cần người dùng/nhóm trưởng/AI/Frontend duyệt riêng.
