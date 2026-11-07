# Held-out v2: hướng dẫn xây dựng và gán nhãn

Bộ dữ liệu này dùng để đánh giá **khâu phát hiện rủi ro trong hợp đồng thuê trọ** của AI Engine, trên các điều khoản mà hệ thống chưa từng được chỉnh sửa theo. Tập này do **chủ dự án hoặc thành viên nhóm** viết và gán nhãn. AI Engine chỉ cung cấp định dạng (`schema.json`), tài liệu này và script kiểm tra. AI Engine **không** viết hay sửa nhãn.

> Held-out chỉ có giá trị khi người gán nhãn **không biết** cách hệ thống đang chọn rủi ro. Vì vậy:
> - **Không** đọc mã renderer, prompt, quy tắc chọn điều khoản hay bộ tách câu của AI Engine.
> - **Không** sao chép điều khoản từ repo, từ các bộ test hiện có, từ báo cáo hoặc từ ví dụ trong tài liệu này.
> - **Không** đưa dữ liệu cá nhân thật (tên, số điện thoại, địa chỉ, số tài khoản, CCCD). Dùng tên giả hoặc "Bên A/Bên B".

## 1. Tệp trong thư mục này

| Tệp | Ai tạo | Ý nghĩa |
|---|---|---|
| `README.md` | AI Engine | Tài liệu này |
| `schema.json` | AI Engine (sinh từ model) | Định dạng một case |
| `cases.jsonl` | **Bạn / nhóm** | Mỗi dòng là một case, dạng JSON trên **một dòng** |
| `FROZEN_SHA256` | AI Engine, khi đóng băng | Hash SHA-256 của `cases.jsonl`, hex **chữ thường** (mục 6) |

## 2. Định dạng một case

Mỗi case có một **điều khoản mục tiêu** (`target_clause_id`) cần chấm. Các điều khoản khác trong `clauses` chỉ thêm khi cần, ví dụ điều khoản được dẫn chiếu (`Điều N`).

Tên trường **phải đúng**: trường lạ hoặc viết sai tên sẽ bị từ chối.

| Trường | Kiểu | Ghi chú |
|---|---|---|
| `case_id` | chuỗi | Duy nhất trong tệp. Ví dụ `hv2-001` |
| `author` | chuỗi | Tên viết tắt người gán nhãn |
| `phenomena` | danh sách (≥1) | Hiện tượng mà case kiểm tra (mục 4) |
| `topics` | danh sách | Chủ đề liên quan (mục 4) |
| `clauses` | danh sách (≥1) | Mỗi phần tử có `clause_id` (duy nhất) và **một trong hai dạng**: (a) `page_number` + `text` cho điều khoản nằm trên **một trang**; (b) `segments` cho điều khoản **kéo dài qua nhiều trang**: danh sách các đoạn, mỗi đoạn có `page_number` và `text`. Các trang trong `segments` phải **liền nhau** (5, 6, 7…). Không dùng cả hai dạng cùng lúc |
| `target_clause_id` | chuỗi | `clause_id` của điều khoản cần chấm |
| `gold.no_risk` | true/false | `true` nếu điều khoản **không có** điểm nào cần chú ý |
| `gold.risky_units` | danh sách | Rỗng nếu `no_risk` là `true`; **bắt buộc có ≥1** nếu `no_risk` là `false` |
| `gold.reviewer_notes` | chuỗi | Không bắt buộc. Ghi những cách hiểu sai cần tránh |

**Mỗi `risky_unit`** là một câu hoặc ý chứa rủi ro trong điều khoản mục tiêu:

| Trường | Ghi chú |
|---|---|
| `start`, `end` | Vị trí trong `text` của điều khoản mục tiêu (xem quy tắc offset). Bao **trọn câu hoặc ý** chứa rủi ro, không chỉ một cụm |
| `severity` | `must_flag`: hệ thống bắt buộc phải nêu. `nice_to_flag`: nêu thì tốt, không nêu không bị tính là bỏ sót |
| `acceptable_risk_types` | **Mọi** loại rủi ro bạn thấy hợp lý cho câu này (≥1). Không chỉ chọn một |
| `acceptable_topics` | Các chủ đề hợp lý (có thể để rỗng) |
| `qualifier_spans` | Các đoạn trong câu mà **nếu bị cắt mất thì nghĩa đổi**: phủ định, điều kiện, ngoại lệ, mốc thời gian, số tiền. Mỗi đoạn có `start`, `end`, `kind` |
| `references` | Mỗi dẫn chiếu kiểu "Điều N", "khoản N", "điểm a": `label` và `expected` = `found` nếu điều được dẫn chiếu **có** trong `clauses`, `not_found` nếu không |

**Quy tắc offset.** Offset đếm theo **ký tự Unicode**, bắt đầu từ 0, `end` không bao gồm, trên **văn bản đầy đủ của điều khoản mục tiêu** đã chuẩn hóa **NFC**.
- Điều khoản một trang: văn bản đầy đủ chính là `text`.
- Điều khoản nhiều trang: văn bản đầy đủ là các đoạn trong `segments` **nối với nhau bằng đúng một ký tự xuống dòng `\n`**. Ký tự này chiếm 1 vị trí. Một đoạn (ví dụ một điều kiện) bị ngắt giữa hai trang sẽ chứa ký tự `\n` đó.
- `qualifier_spans` phải nằm trong `[start, end]` của unit chứa nó.

Cách đếm dễ nhất, tránh đếm tay:

```python
full_text = "\n".join(segment_texts)            # ghép đúng như hệ thống
start = full_text.index("nếu chưa có văn bản")   # vị trí bắt đầu
end = start + len("nếu chưa có văn bản")         # vị trí kết thúc (không bao gồm)
```

**Cách viết điều khoản.** Viết giống hợp đồng thật. Điều khoản nên bắt đầu bằng tiêu đề dạng `Điều N.` để việc tra cứu dẫn chiếu giữa các điều khoản hoạt động.

**Ví dụ minh họa định dạng** (không thuộc bộ dữ liệu; trong `cases.jsonl` phải nằm trên **một dòng**):

```json
{
  "case_id": "example-001",
  "author": "XX",
  "phenomena": [
    "negation",
    "exception_reference_present"
  ],
  "topics": [
    "tenant_obligation"
  ],
  "clauses": [
    {
      "clause_id": "c3",
      "page_number": 1,
      "text": "Điều 3. Khách thăm. Người thuê không được cho khách ở lại qua đêm nếu chưa báo trước cho chủ nhà, trừ trường hợp quy định tại Điều 10."
    },
    {
      "clause_id": "c10",
      "page_number": 2,
      "text": "Điều 10. Trường hợp khẩn cấp. Khi có người nhà ốm nặng, người thuê được cho người thân ở lại qua đêm mà không cần báo trước."
    }
  ],
  "target_clause_id": "c3",
  "gold": {
    "no_risk": false,
    "risky_units": [
      {
        "start": 20,
        "end": 134,
        "severity": "must_flag",
        "acceptable_risk_types": [
          "exception_reference",
          "condition_trigger",
          "time_or_notice"
        ],
        "acceptable_topics": [
          "tenant_obligation"
        ],
        "qualifier_spans": [
          {
            "start": 31,
            "end": 41,
            "kind": "negation"
          },
          {
            "start": 66,
            "end": 96,
            "kind": "condition"
          },
          {
            "start": 98,
            "end": 133,
            "kind": "exception"
          }
        ],
        "references": [
          {
            "label": "Điều 10",
            "expected": "found"
          }
        ]
      }
    ],
    "reviewer_notes": "Ví dụ minh họa định dạng; không thuộc bộ dữ liệu."
  }
}
```

**Ví dụ điều khoản kéo dài qua hai trang** (dùng `segments`). Văn bản đầy đủ là trang 5, ký tự `\n`, rồi trang 6; điều kiện và ngoại lệ nằm ở trang 6, còn phủ định nằm ở trang 5:

```json
{
  "case_id": "example-002",
  "author": "XX",
  "phenomena": [
    "negation",
    "condition_cross_page",
    "exception_inline"
  ],
  "topics": [
    "tenant_obligation"
  ],
  "clauses": [
    {
      "clause_id": "c6",
      "segments": [
        {
          "page_number": 5,
          "text": "Điều 6. Vật nuôi. Người thuê không được nuôi chó hoặc mèo trong phòng, kể cả tạm thời,"
        },
        {
          "page_number": 6,
          "text": "nếu chưa có văn bản đồng ý của chủ nhà, trừ cá cảnh nuôi trong bể kín."
        }
      ]
    }
  ],
  "target_clause_id": "c6",
  "gold": {
    "no_risk": false,
    "risky_units": [
      {
        "start": 18,
        "end": 157,
        "severity": "must_flag",
        "acceptable_risk_types": [
          "condition_trigger",
          "responsibility_scope",
          "exception_reference"
        ],
        "acceptable_topics": [
          "tenant_obligation"
        ],
        "qualifier_spans": [
          {
            "start": 29,
            "end": 39,
            "kind": "negation"
          },
          {
            "start": 87,
            "end": 125,
            "kind": "condition"
          },
          {
            "start": 127,
            "end": 156,
            "kind": "exception"
          }
        ],
        "references": []
      }
    ],
    "reviewer_notes": "Ví dụ minh họa điều khoản qua hai trang; không thuộc bộ dữ liệu."
  }
}
```

Ở ví dụ này, trang 5 dài 86 ký tự nên ký tự `\n` nằm ở vị trí 86 và trang 6 bắt đầu ở vị trí 87.

## 3. Quy mô và phân bổ tối thiểu

Khoảng **30 case**. Một case có thể thuộc nhiều hiện tượng.

| Nội dung | Tối thiểu |
|---|---|
| Điều khoản bình thường, **không có** điểm cần chú ý (`no_risk: true`, hiện tượng `normal`) | 5 |
| Có phủ định ("không được", "không phải"…) | 4 |
| Có ngoại lệ, gồm cả ngoại lệ trong câu và dẫn chiếu sang điều khác; **ít nhất 1 case dẫn chiếu tới điều không có trong `clauses`** (`not_found`) | 4 |
| Điều kiện nằm ở câu kế bên | 4 |
| Điều khoản kéo dài qua hai trang (dùng `segments`), có điều kiện, phủ định hoặc ngoại lệ nằm ở trang sau hoặc bị ngắt giữa hai trang; **đủ cả ba loại** (điều kiện, phủ định, ngoại lệ), hiện tượng `condition_cross_page` | 3 |
| Dùng "Bên A/Bên B" với vai trò khác nhau giữa các case (khi thì chủ nhà, khi thì người thuê, và ghi rõ trong một điều khoản định nghĩa) | 3 |
| Từ ngữ mơ hồ hoặc hai câu có thể mâu thuẫn | 3 |
| Mỗi nhóm chủ đề dưới đây có ≥1 case | 8 nhóm |
| **Khuyến nghị:** điều khoản dài có điều kiện, phủ định hoặc ngoại lệ nằm cách câu rủi ro hơn một câu, hiện tượng `condition_cross_window` | 3 |

Tám nhóm chủ đề và giá trị `topics` tương ứng: tiền cọc (`deposit`); điện, nước (`electricity`, `water`); sửa chữa (`repair`); chấm dứt hợp đồng (`termination`); bồi thường (`compensation`); vào phòng, riêng tư (`privacy`); tăng hoặc điều chỉnh giá (`price_change`); nghĩa vụ chung của các bên (`tenant_obligation`, `landlord_obligation`).

Hãy viết đa dạng cách diễn đạt: số viết bằng chữ và bằng số, các đơn vị thời gian khác nhau (ngày, tuần, tháng), câu dài nhiều mệnh đề, và cùng một ý nhưng khác từ ngữ.

**Điều khoản qua nhiều trang.** Dùng `segments`, mỗi đoạn là phần chữ nằm trên một trang, các trang liền nhau. Ngắt trang có thể rơi ở bất kỳ chỗ nào trong câu, kể cả giữa một điều kiện, một phủ định ("không" ở cuối trang, "được" ở đầu trang kế) hoặc một ngoại lệ. Mỗi đoạn mang số trang riêng nên hệ thống truy ngược được nguồn của từng phần chữ về đúng trang.

**Giới hạn.** Bộ này đưa điều khoản **đã ghép sẵn** vào hệ thống. Nó kiểm tra cách hệ thống giữ ngữ cảnh khi điều khoản trải qua nhiều trang, **không** kiểm tra bước tự ghép các đoạn thành một điều khoản từ kết quả OCR.

## 4. Giá trị hợp lệ

**`phenomena`:** `normal`, `negation`, `exception_inline`, `exception_reference_present`, `exception_reference_absent`, `condition_adjacent`, `condition_cross_page`, `condition_cross_window`, `symmetric_right`, `party_labels_custom`, `multiple_periods`, `vague_term`, `conflict`, `paraphrase`.

**`condition_cross_window`:** điều kiện, phủ định hoặc ngoại lệ nằm cách câu rủi ro hơn một câu, đủ xa để rơi vào window khác khi điều khoản dài bị chia (Full-Clause Screening). Dùng cho điều khoản dài; chỉ số này được báo riêng, vì hệ thống đã biết giới hạn đó.

**`topics`:** `deposit`, `termination`, `repair`, `compensation`, `privacy`, `electricity`, `water`, `tenant_obligation`, `landlord_obligation`, `price_change`.

**`severity`:** `must_flag`, `nice_to_flag`.

**`kind` của `qualifier_spans`:** `negation`, `condition`, `exception`, `time`, `amount`.

**`acceptable_risk_types`** (13 loại; mô tả để chọn nhãn, không phải câu hiển thị cho sinh viên):

| Giá trị | Nhóm rủi ro |
|---|---|
| `condition_trigger` | Điều kiện kích hoạt: khi nào điều khoản được áp dụng |
| `discretion` | Một bên được tự quyết định |
| `responsibility_scope` | Phạm vi ai chịu trách nhiệm hoặc chi phí |
| `amount_basis` | Cách tính tiền: đơn giá, cách đo |
| `deposit_terms` | Giữ, trừ hoặc hoàn tiền cọc |
| `time_or_notice` | Mốc thời gian, thời hạn, cách thông báo |
| `termination_exit` | Chấm dứt hợp đồng, trả phòng |
| `penalty_or_compensation` | Phạt, bồi thường |
| `entry_privacy` | Vào phòng, quyền riêng tư |
| `price_change` | Tăng hoặc điều chỉnh giá |
| `exception_reference` | Ngoại lệ, kể cả dẫn chiếu sang điều khác |
| `vague_term` | Từ ngữ có thể hiểu theo nhiều cách |
| `possible_conflict` | Hai câu có thể quy định khác nhau |

## 5. Kiểm tra trước khi giao

Từ thư mục `backend`:

```powershell
$env:PYTHON_DOTENV_DISABLED='1'
.\.venv\Scripts\python.exe -c "from scripts.risk_heldout_v2 import load_cases, CASES_PATH; print(len(load_cases(CASES_PATH)), 'cases OK')"
```

Lệnh sẽ báo **số dòng** có lỗi (JSON sai, trường lạ, offset ngoài văn bản, `case_id` trùng…). Hãy sửa cho tới khi in ra `... cases OK`. Nhãn do người gán nhãn quyết định; khi có lỗi, hãy sửa lại tệp của bạn.

## 6. Đóng băng và đánh giá

1. Bạn giao `cases.jsonl` đã qua bước kiểm tra ở mục 5.
2. Khi giao, bạn tự tính SHA-256 của `cases.jsonl` và gửi qua kênh riêng (tin nhắn hoặc ticket). AI Engine tính lại hash tại chỗ và **chỉ khi hai hash trùng** mới ghi `FROZEN_SHA256`, **trước lần đo đầu tiên**. Hash phải là hex **chữ thường**: `(Get-FileHash cases.jsonl -Algorithm SHA256).Hash.ToLower()`. `Get-FileHash` trả chữ HOA, và hash chữ HOA bị từ chối (`hash_mismatch`).
3. Từ lúc đó **không sửa** `cases.jsonl`. Một bài kiểm tra sẽ so hash mỗi lần chạy.
4. Nếu sau khi xem kết quả mà AI Engine hoặc người gán nhãn chỉnh danh mục, prompt, bộ tách câu hay nhãn, thì **lần đo kế tiếp không còn được gọi là held-out**.

## 7. Rubric cho người đánh giá (dùng khi chạy thử với mô hình thật, sau Phase 1)

Với mỗi rủi ro mà hệ thống hiển thị trong một case, người đánh giá trả lời:

1. Rủi ro này có nằm trên một `risky_unit` đã gán nhãn không?
2. Loại rủi ro có thuộc `acceptable_risk_types` của unit đó không?
3. Chữ hiển thị có gây hiểu sai không?
   - `không`;
   - `nhẹ`: nhắc sai chỗ nhưng không sai sự thật;
   - `nghiêm trọng`: người đọc dễ hiểu sai quyền, nghĩa vụ, hoặc hiểu rằng một sự kiện đã xảy ra.
4. Ghi chú.

Phần này chưa được đo trong Phase 1. Số liệu tự động của Phase 1 (bỏ sót, chọn sai loại, nhắc thừa, giữ ngữ cảnh) được tính từ nhãn trong tệp này.
