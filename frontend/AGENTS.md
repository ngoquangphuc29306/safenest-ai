# SafeNest AI — Frontend Agent Instructions

> Phạm vi: toàn bộ thư mục `frontend/`. File này **bổ sung**, không thay thế, `../AGENTS.md`.
> Trước khi sửa code, đọc `../AGENTS.md`, `../README.md`, `../docs/architecture/DECISION_LOG.md`, `../docs/architecture/SYSTEM_ARCHITECTURE.md`, `../docs/api/API_CONTRACT.md` và tài liệu liên quan nếu các đường dẫn tồn tại. Báo rõ tài liệu thiếu hoặc xung đột; không tự giả định một quyết định kiến trúc đã được duyệt.

## 1. Nguyên tắc làm việc

- Chỉ sửa các file liên quan trực tiếp đến yêu cầu. Kiểm tra `git status` và diff trước khi sửa; bảo toàn mọi thay đổi local.
- Khảo sát `package.json`, cấu trúc `src/`, router, state management, hệ thống styling, scripts và conventions hiện có trước khi viết code.
- **Không tự ý** đổi framework, thêm dependency, nâng version, đổi bundler, router, kiến trúc thư mục hoặc áp dụng một design system khác. Nếu cần, giải thích phương án và hệ quả trước.
- Không mặc định dự án dùng TypeScript, Tailwind, Vite, Next.js hay thư viện bất kỳ khi chưa kiểm tra thực tế.
- Tái sử dụng component, hook, utility, token, asset và convention hiện có; tránh code trùng lặp hoặc abstraction không cần thiết.
- Ưu tiên thay đổi nhỏ, dễ review, có thể kiểm thử và hoàn tác. Không tự commit/push/merge nếu chưa được yêu cầu.

## 2. React và tổ chức code

- Ưu tiên functional components và hooks; tách component khi cần tái sử dụng, đọc hiểu hoặc kiểm thử, không tách máy móc.
- Chỉ dùng hooks ở top-level của component hoặc custom hook; khai báo dependencies đúng và xử lý cleanup cho effect/subscription.
- Không lạm dụng `useEffect` để tính derived state; không dùng `useMemo`/`useCallback` đại trà khi chưa có lý do.
- Không mutate props/state trực tiếp. Dùng key ổn định cho danh sách; tránh dùng index làm key khi danh sách có thể sắp xếp, thêm hoặc xóa.
- Giữ tách biệt các trách nhiệm khi phù hợp: UI components, page/feature, hooks, API client, validation/types và utilities theo cấu trúc sẵn có.
- Luôn xử lý các trạng thái loading, empty, error, success và disabled nếu tính năng có các trạng thái đó.
- Nếu dự án dùng TypeScript: khai báo kiểu dữ liệu rõ ràng, ưu tiên type từ hợp đồng API; tránh `any`, non-null assertion và cast không có căn cứ. Nếu dùng JavaScript: tuân thủ patterns và lint rules hiện tại.
- Điều hướng, biểu mẫu và quản lý trạng thái phải tương thích với thư viện đang sử dụng; không tạo hệ thống song song.

## 3. Figma MCP và triển khai thiết kế

- Khi nhiệm vụ có link/frame Figma, sử dụng công cụ Figma MCP khả dụng để đọc design context, ảnh chụp frame, cấu trúc component và asset **trước** khi triển khai. Nếu chưa kết nối hoặc không truy cập được, báo rõ hạn chế; không khẳng định đã xem frame.
- Xác định chính xác frame/page và breakpoint được yêu cầu. Đối chiếu hierarchy, Auto Layout, spacing, sizing, typography, color, radius, border, shadow, icon và hình ảnh.
- Tôn trọng thiết kế gốc nhưng ưu tiên giao diện hoạt động thực tế và accessibility. Với điểm chưa xác định (responsive, hover, empty/error states, hành vi prototype), nêu giả định thay vì tự coi đó là yêu cầu đã chốt.
- Không dùng ảnh chụp toàn bộ frame để giả làm giao diện; triển khai các thành phần bằng code có thể tương tác. Không dùng base64/screenshot thay asset thật khi không cần thiết.
- Tái sử dụng component/tokens hiện có. Trích xuất tokens lặp lại theo cách dự án đang dùng; không hard-code nhiều giá trị khác nhau cho cùng một vai trò UI.
- Ưu tiên Lucide icons nếu dự án đã cài; nếu chưa có, kiểm tra lựa chọn hiện tại và đề xuất trước khi thêm package. Không tự thay đổi style icon trên thiết kế.
- Khi có môi trường chạy và công cụ hỗ trợ, chụp ảnh giao diện triển khai và so sánh với Figma ở cùng kích thước viewport. Báo các khác biệt còn tồn tại.

## 4. Responsive và accessibility

- Xây dựng theo breakpoint và hành vi thực tế của giao diện; không giả định chỉ có một kích thước màn hình.
- Tránh chiều rộng cố định gây tràn ngang; kiểm tra mobile, tablet, desktop khi tính năng có hỗ trợ những viewport này.
- Dùng HTML semantic, heading hợp lý, `label` cho input, `button` cho hành động và link cho điều hướng.
- Bảo đảm thao tác bàn phím, trạng thái focus dễ nhận biết, alt text phù hợp, thông báo lỗi có thể hiểu và không dựa duy nhất vào màu sắc.
- Ưu tiên reduced-motion khi có animation; giữ tương phản và kích thước vùng bấm hợp lý.
- Không hy sinh khả năng sử dụng chỉ để khớp pixel tuyệt đối với thiết kế.

## 5. API, dữ liệu và bảo mật

- Tuân thủ `../docs/api/API_CONTRACT.md` và conventions API client hiện tại. Không tự bịa endpoint, request/response field, role, trạng thái hoặc mã lỗi.
- Giữ xử lý nghiệp vụ nhạy cảm và kiểm tra quyền ở backend; frontend chỉ hỗ trợ UX, không được xem là cơ chế bảo vệ dữ liệu.
- Không tin dữ liệu nhận từ client/server khi chưa kiểm tra kiểu và trạng thái cần thiết. Không hiển thị hoặc log token, mật khẩu, hợp đồng riêng tư hay dữ liệu nhạy cảm.
- Không đọc/in file `.env` thật; dùng `.env.example` khi cần mô tả cấu hình. Chỉ sử dụng biến môi trường public phía client theo cơ chế framework hiện có; không đưa service-role key hoặc secrets vào bundle frontend.
- Xử lý timeout, network failure, unauthorized/forbidden, validation error và response bất thường phù hợp với API contract.
- Nếu backend/API chưa sẵn sàng, tách mock data khỏi API thật, gắn nhãn mock rõ ràng và không trình bày mock như tích hợp đã hoàn tất.

## 6. Hiệu năng và chất lượng trải nghiệm

- Hạn chế render và effect không cần thiết; chỉ tối ưu sau khi xác định nguyên nhân hoặc có bằng chứng.
- Dùng asset hợp lý (kích thước, định dạng, lazy loading khi phù hợp) và tránh layout shift.
- Hạn chế bundle phình to; xem xét tác động khi thêm thư viện, ảnh lớn hoặc animation.
- Với danh sách dài hoặc tìm kiếm, cân nhắc pagination/debounce/virtualization theo nhu cầu và API contract; không thêm tùy tiện.
- Ưu tiên trải nghiệm rõ ràng: skeleton/loading, empty state, validation, feedback sau thao tác và thông báo lỗi hữu ích.

## 7. Kiểm thử và xác minh

- Trước khi chạy, kiểm tra scripts thực tế trong `frontend/package.json`; không bịa lệnh `lint`, `test`, `typecheck` hoặc `build` khi dự án không có.
- Chạy các kiểm tra liên quan đến phần vừa sửa (lint, typecheck, unit/component tests, build) nếu sẵn có; báo chính xác lệnh, kết quả và lỗi.
- Khi có Playwright hoặc công cụ browser được cấu hình, kiểm thử luồng người dùng chính, responsive, trạng thái lỗi và tương tác bàn phím. Không khẳng định đã test trình duyệt nếu chưa thực hiện.
- Với UI Figma, kiểm tra bố cục, tràn khung, kích thước, nội dung, ảnh/icon, điều hướng và states ở viewport mục tiêu.
- Không sửa backend, database hoặc hợp đồng API chỉ để frontend test pass. Báo rõ blocker cần phối hợp nhóm.
- Không bỏ qua hoặc tắt kiểm thử, lint, TypeScript checks để làm task đạt giả tạo.

## 8. Các luồng SafeNest AI cần chú ý

- Các màn hình có thể gồm Trang chủ, Tìm kiếm/kết quả, Chi tiết phòng, SafeRoom, Đã lưu/Đã giao dịch, Trò chuyện, Scan và Hợp đồng. Đây là **phạm vi sản phẩm tham khảo**, không chứng minh tất cả màn hình/tính năng đã triển khai.
- Mỗi luồng phải phân biệt UI demo, dữ liệu mock và chức năng đã kết nối API thật.
- Với thông tin phòng, hình ảnh, giá, tiện ích, trạng thái lưu, giao dịch và hợp đồng: lấy theo nguồn dữ liệu/schema đã được xác nhận; không tự đặt business rules.
- Không tự tạo chức năng AI scan, đánh giá pháp lý hoặc xác minh chủ trọ chỉ từ giao diện; các luồng này phải tuân thủ hợp đồng backend/AI và trạng thái tích hợp thực tế.

## 9. Quy trình cho mỗi yêu cầu

1. Đọc hướng dẫn cấp repo và file liên quan; xác định yêu cầu, phạm vi, ràng buộc.
2. Kiểm tra code thực tế, `git status` và các thay đổi local trước khi sửa.
3. Với task Figma: đọc đúng frame/context và xác định assets, tokens, states, responsive.
4. Đề xuất kế hoạch ngắn cho thay đổi nhiều bước; nêu giả định quan trọng hoặc thiếu thông tin.
5. Triển khai thay đổi tối thiểu, theo conventions của codebase.
6. Chạy kiểm tra có sẵn; xem diff để tránh thay đổi ngoài phạm vi.
7. Báo cáo: file đã sửa, hành vi đã làm, kiểm thử đã chạy và kết quả, chênh lệch Figma còn lại, phần mock/chưa tích hợp, blocker và bước tiếp theo.

## 10. Thứ tự ưu tiên khi có xung đột

- Tuân thủ hướng dẫn cấp cao hơn và `../AGENTS.md` của repo.
- Tôn trọng quyết định kiến trúc, API contract và hướng dẫn bảo mật đã được nhóm chốt.
- Tuân thủ cấu trúc và công nghệ hiện có; file này không cấp quyền tự ý thay đổi chúng.
- Nếu thiết kế Figma xung đột hợp đồng API, bảo mật hoặc accessibility, nêu xung đột và đề xuất phương án thay vì tự ý quyết định.
