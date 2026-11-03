# Legal Reasoning generalization audit

**Phạm vi:** AI Engine MVP nội bộ trên `feature/ai-reasoning-improvements`. Kiểm tra offline; chưa gọi Gemini, Embedding hoặc Supabase và chưa có phê duyệt nội dung pháp lý bởi human reviewer.

## 1. Phân loại guard và giới hạn cũ

| Kiểm tra | Loại | Nhận xét |
|---|---|---|
| Pydantic candidate, giới hạn số item, issue coverage | Invariant cấu trúc | Xác nhận hình dạng và đủ issue đã được grounding, không xác nhận ngữ nghĩa. |
| Exact quote trong một source segment, offset/hash; reference index, quote và identity lấy từ backend | Invariant provenance | Giữ fail-closed. Quote đúng vẫn có thể đi kèm diễn giải sai. |
| Số/identifier có trong nguồn, topic của quote, ngôn ngữ tiếng Việt | Keyword/regex | Chặn một số claim bịa; có thể bỏ lọt cùng số nhưng sai đơn vị hoặc sai quan hệ, và từ chối cách viết số khác tương đương. |
| Chủ thể, phủ định, hành động, ngoại lệ, thời hạn trong legal observation | Keyword/regex + heuristic ngữ nghĩa | Có thể phát hiện sai lệch rõ; không chứng minh paraphrase đúng pháp lý. Một số từ đồng nghĩa hợp lệ vẫn có thể bị từ chối. |
| “bên nào / bên vi phạm” đi cùng bất kỳ tên một phía trong risk | Quy tắc xuất phát từ Điều 4 | Từ chối cả câu hỏi trung lập nhắc đến bên thuê/chủ nhà. Không bắt được việc đảo quyền bất đối xứng nếu cả hai bên có mặt trong câu nguồn. |
| “báo trước N ngày” và “thống nhất” phải cùng xuất hiện trong một câu hỏi | Quy tắc xuất phát từ Điều 4 | Không chứng minh hai câu nguồn áp dụng cùng một trigger; tạo false rejection với hợp đồng khác hoặc câu hỏi diễn đạt khác. |
| “hao mòn” trong risk cọc phải có dấu hiệu giả định và câu hỏi cùng từ | Quy tắc xuất phát từ Điều 4 | Gắn với một cụm từ và một chủ đề; bỏ lọt khẳng định khấu trừ khác, từ chối câu hỏi hợp lý dùng từ khác. |
| Ngoại lệ chỉ nhận “trừ trường hợp quy định tại khoản N” | Quy tắc xuất phát từ Điều 4 | Bỏ lọt “tại khoản”, “theo điều”, “tại điểm” và số khác. |

## 2. Thay đổi nhỏ đã thực hiện

- Prompt yêu cầu xác định actor, beneficiary, action và qualifier theo từng risk; phân biệt quyền đối xứng/bất đối xứng, sự kiện/suy luận/câu hỏi, và không suy diễn quy tắc thông báo bên cạnh cho mọi trường hợp. Không thêm example mang số ngày hay điều khoản mẫu.
- Actor guard so chủ thể của một **khẳng định về hành động** với nguồn: chặn gán quyền đối xứng cho một bên và chặn đảo chủ thể của quyền bất đối xứng khi có cấu trúc rõ. Việc chỉ nhắc một bên trong câu hỏi không còn là lý do từ chối.
- Bỏ yêu cầu cứng về câu hỏi chứa đồng thời thời hạn báo trước và sự thống nhất. Không có kiểm tra tự động nào chứng minh quan hệ giữa hai câu này; output không chắc chắn tiếp tục cần review.
- Thay guard chỉ nhắm “hao mòn” bằng phát hiện khẳng định khoản trừ/giữ/mất đã xảy ra khi nguồn không có khẳng định tương ứng. Câu hỏi có điều kiện vẫn được giữ. Chặn thêm khái quát hóa “mọi trường hợp / luôn luôn” khi quote không hỗ trợ.
- Nhận dẫn chiếu ngoại lệ đến khoản, điều hoặc điểm với chỉ số khác nhau; khi excerpt thiếu nội dung được dẫn chiếu, observation phải nêu đúng giới hạn đó và không mô tả nội dung chưa có. Giữ nguyên reference binding, source hash, legal status và `ValidatedEvidence` policy.

## 3. Lỗi đã khắc phục và kiểm thử

- Synthetic positive/negative: chủ thể đối xứng, quyền chỉ của bên thuê và bên cho thuê, nhắc actor trong câu hỏi, đảo chủ thể dù quote chính xác; thời hạn 7/15/30/60 ngày và không có số ngày; điều kiện kết hợp hoặc mâu thuẫn; cọc, thanh toán tiền thuê, điện, nước, sửa chữa, chấm dứt, bồi thường; suy luận khoản trừ, khái quát hóa điều kiện; dẫn chiếu thiếu nội dung tại khoản/điều/điểm.
- Trong ma trận synthetic mới, 22 trường hợp được gán nhãn chấp nhận và 16 trường hợp được gán nhãn từ chối đều cho kết quả mong đợi; thêm một test report xác nhận fallback nguyên khối. Đây là số case đã chọn, **không phải** ước lượng tỷ lệ false acceptance/false rejection trên hợp đồng thật.
- Test report xác nhận proposal sai bị từ chối nguyên khối, không đưa claim sai vào risk hoặc legal observation và vẫn giữ risk deterministic gắn source hash.
- Saved live artifact được replay chỉ khi có private fixture; các test này skip nếu artifact không có trong workspace. Fixture và raw Gemini output không bị sửa.
- Targeted AI tests: **61 passed, 7 skipped** (các private artifact không có trong workspace). Full backend suite sau khi chuyển pytest temp vào workspace: **708 passed, 19 skipped, 6 failed**. Sáu lỗi đều ở `test_gemini_embedding_live_smoke.py`, do môi trường Python thiếu dữ liệu múi giờ `Asia/Ho_Chi_Minh` (`tzdata` không có); không xuất phát từ reasoning. Lượt đầu dùng temp mặc định bị sandbox từ chối, nên đã chạy lại với `--basetemp` trong workspace. Ruff, `pip check`, `git diff --check` đều đạt; có warning deprecation của pytest-asyncio và Starlette/TestClient.

## 4. False acceptance / false rejection còn lại

- Regex không hiểu đồng nghĩa, phủ định lồng nhau, nhiều quyền khác nhau trong một câu hoặc nội dung mâu thuẫn giữa nhiều điều khoản. Một claim sai dùng động từ khác hoặc đổi quan hệ điều kiện vẫn có thể lọt; một paraphrase hợp lệ khác từ khóa có thể bị từ chối. Exact quote và số trùng nguồn không đủ chứng minh nội dung diễn giải đúng.
- Guard khoản trừ chỉ nhận các dạng khẳng định rõ; các suy luận sai khác vẫn cần human review. Guard ngoại lệ chỉ nhận dẫn chiếu theo cấu trúc đã nêu; nội dung ngoại lệ ở văn bản khác hoặc định dạng heading lạ có thể bị coi là thiếu context.
- `reasoning_status=uncertain` và nhãn legal observation yêu cầu human review không thay đổi. Không tự nâng source-checked context thành evidence-grade hoặc khẳng định hiệu lực/phạm vi áp dụng.

## 5. Partial acceptance

Giữ **atomic rejection**. `explanation`, `unclear_points` và `questions` là trường dùng chung cho nhiều risks; một legal observation có thể dựa vào kết luận hoặc cách diễn đạt của risk khác. DTO hiện không ghi dependency giữa item và các trường cấp proposal. Vì vậy không thể chứng minh độc lập grounding và report-level consistency cho từng item chỉ bằng validation hiện có. Tách nhận riêng item cần thiết kế dependency và kiểm chứng rộng hơn, vượt phạm vi bản sửa nhỏ này.

## 6. Kiểm chứng tiếp theo

Offline tests chỉ đo hành vi validator và fallback với các case đã chọn. Cần một tập hợp hợp đồng đa dạng được reviewer gán nhãn để đo false acceptance/false rejection, sau đó mới cân nhắc live Gemini run có ngân sách và phê duyệt riêng. Human reviewer vẫn cần xác nhận chủ thể, điều kiện, ngoại lệ, hiệu lực và phạm vi áp dụng của từng legal observation. Không thể kết luận đã hết limitation từ test offline.
