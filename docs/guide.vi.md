# Hướng dẫn

[English](guide.md) | Tiếng Việt

Các prompt trong [`flow/`](../flow) chính là bộ luật. Trang này giải thích chúng và chỉ cách tinh chỉnh.

## Mỗi agent phải nạp những gì

| Agent | Nạp | Khoảng |
|---|---|---|
| Mọi agent con | `core.md` | 2.500 token |
| Lead khi làm việc nhỏ | `core.md` | 2.500 token |
| Lead khi có đội | `core.md` và `lead.md` | 6.400 token |
| Lead gặp tình huống hiếm | thêm một playbook | mỗi file 170 đến 430 token |

Agent biết mình là ai nhờ tin nhắn đầu tiên. Nếu tin đó bắt đầu bằng `role:` hoặc `accept:` thì nó là agent con. Nếu không, nó là Lead. Cách này đúng với mọi kiểu mở phiên, kể cả khi không chọn profile.

## Gói tin

Lead gửi đi một gói tin và nhận về một gói tin. Hai chiều dùng chung các mục, mục nào trống thì bỏ.

```text
role: peer
accept: an expired coupon is refused with a clear message. `npm test -- coupon`
goal: refuse expired coupons at checkout
out: expired and expiring-today cases are tested
files: src/coupon/validate.ts | the check; test/coupon.test.ts | the tests
design: compare in the shop's time zone; reuse isPast() from src/time.ts
refs: src/time.ts:12-30 | isPast()
constraints: do not change the price calculation
review: full
```

```text
status: done
changed: src/coupon/validate.ts; test/coupon.test.ts
check: `npm test -- coupon` -> 14 passed
unknowns: the API returns the end date without a time zone; read as shop time
```

| Trạng thái | Nghĩa |
|---|---|
| done | lệnh kiểm tra đã qua, đã tự đọc lại phần mình sửa |
| defect | từ reviewer: có luật đã viết bị vi phạm, hoặc có lỗi thật |
| question | điều chỉ Lead hoặc bạn mới quyết được, kèm các lựa chọn và phương án mặc định |
| handoff | ngữ cảnh đã đầy, agent mới làm tiếp |
| blocked | không làm tiếp được, kèm lỗi |

## Mức kiểm tra

| Mức | Dùng cho | Ai kiểm |
|---|---|---|
| skip | tài liệu, câu chữ, thay đổi lặp theo khuôn, hoặc khi lệnh kiểm tra tự nó đã chứng minh đủ | Lead tự chạy lệnh kiểm tra |
| full | logic | Reviewer |
| strict | tiền, đăng nhập, dữ liệu, migration, deploy, ký ứng dụng, đường dẫn được bảo vệ | Peer-strong làm, Reviewer-strict chấm |
| +ui | những gì nhìn thấy trên màn hình | Reviewer-ui mở app đang chạy |

Reviewer chỉ được chặn khi có luật đã viết ra bị vi phạm, hoặc có lỗi thật. Nhờ vậy số vòng sửa ít đi. Sau ba vòng, Lead sẽ hỏi bạn.

## Luật về ngữ cảnh

Mỗi lượt gọi model đều gửi lại toàn bộ cuộc trò chuyện. Phần đã lưu cache thì rẻ, nhưng lượt nào cũng phải trả. Vì vậy ngữ cảnh cũ là khoản tốn nhất.

Khi nào nên thay một agent đã chạy lâu bằng agent mới? Agent mới tốn một lần để đọc lại các file liên quan. Sau đó lượt nào cũng rẻ hơn. Bảng dưới cho biết sau bao nhiêu lượt gọi nữa thì agent mới bắt đầu có lợi:

| Ngữ cảnh cũ | Đọc lại 10k token | 20k | 30k |
|---|---|---|---|
| 80k | 5 | 10 | 20 |
| 120k | 3 | 5 | 7 |
| 150k | 2 | 3 | 5 |
| 200k | 1 | 2 | 3 |

Vì vậy quy trình làm như sau:

- Ticket mới thì dùng builder mới. Chỉ gọi lại builder cũ để sửa lỗi hoặc trả lời câu hỏi.
- Trước khi gọi lại, Lead hỏi Paseo xem ngữ cảnh của agent đó lớn cỡ nào (`get_agent_status`). Nếu vượt giới hạn, hoặc agent đã nghỉ hơn 50 phút nên cache không còn, thì mở agent mới kèm phần bàn giao.
- Giữa hai ticket, Lead ghi lại trạng thái rồi nén ngữ cảnh của mình.

**Sao không nén (compact) builder?** Ticket, code và phần thay đổi đều nằm trên đĩa, nên agent mới đọc được bản gốc chứ không phải bản tóm tắt. Nén cũng là cách tốn hơn: trong 58 lần nén trên OpenCode và 9 lần trên pi, toàn bộ ngữ cảnh bị đọc lại mà không dùng được cache. Với 120.000 token, chi phí đó ngang khoảng 12 lượt gọi của một agent mới (ước tính từ nhật ký của chúng tôi).

Có một ngoại lệ. Builder đang làm dở ticket có thể biết những điều chưa được ghi ở đâu, ví dụ nó đã loại trừ những nguyên nhân nào của một lỗi. Khi đó Lead được nén nó, một lần. Lead gửi `/compact` và bước tiếp theo thành hai tin, tin này ngay sau tin kia. Agent nén xong rồi làm tiếp.

Cả hai tin phải gửi theo kiểu mặc định. Với `activeTurnBehavior: "queue"`, Paseo gộp các tin do agent gửi thành một, và bước tiếp theo bị nuốt vào lệnh `/compact`. Cũng đừng gửi riêng `/compact` rồi đợi: pi không báo xong cho lệnh này, nên Lead sẽ đợi mãi. Chúng tôi đã thử với Paseo 0.22.4 trên Claude Code, Codex, OpenCode và pi. Claude Code báo hai lần: lần đầu lặp lại gói tin cũ, lần sau mới là câu trả lời thật.

## Chứng minh trước khi review

Builder chứng minh từng luật được đánh số trong ticket bằng một test hoặc một lần kiểm tra, và cố ý phá luật rủi ro nhất một lần để thấy test báo lỗi. Màn hình được chạy thử trong trình duyệt thật trước khi reviewer xem. Nếu nhiều ticket theo cùng một khuôn, ticket đầu tiên được làm và review riêng, rồi các lỗi của nó thành luật cho những ticket sau.

## Công cụ

Cả ba nằm trong `flow/bin`, và tự giải thích khi chạy với `--help`.

| Công cụ | Việc |
|---|---|
| `heavy '<lệnh>'` | Cho bộ test, build hoặc trình duyệt chạy khi lượng RAM đo được còn đủ, ai đến trước chạy trước, tính chung mọi agent. Không phải cấu hình gì. `heavy --report` cho xem hàng đợi |
| `ui-check.py` | Mở các trang ở nhiều bề rộng và giao diện sáng tối, thao tác theo một file JSON nhỏ, báo đạt hay lỗi. Cần Playwright |
| `flow-report.py <id của Lead>` | Số lượt gọi, token, lượt chạy không và kết quả review của một việc theo đội |

## Các playbook

| File | Đọc khi |
|---|---|
| [recovery.md](../flow/playbooks/recovery.md) | một agent bị lỗi hoặc bị đóng |
| [worktree.md](../flow/playbooks/worktree.md) | nhiều builder chạy song song, hoặc bạn muốn làm trên nhánh riêng |
| [unattended.md](../flow/playbooks/unattended.md) | bạn nói rằng sẽ không có ai theo dõi |
| [research.md](../flow/playbooks/research.md) | cần thông tin nằm ngoài repo |
| [feature-map.md](../flow/playbooks/feature-map.md) | repo có bản đồ tính năng |

Muốn chạy khi vắng người thì chỉ cần nói: "Làm việc này qua đêm nhé." Lead sẽ đăng trước những gì nó sẽ làm, những gì nó không làm khi chưa có bạn, và khi nào nó dừng. Sáng ra bạn nhận một báo cáo, các câu hỏi còn mở được đánh số sẵn.

## Tinh chỉnh

| Bạn muốn | Sửa ở |
|---|---|
| Phiên dài hơn hoặc ngắn hơn | `--context-cap` khi cài. Dưới 100.000 thì việc bàn giao có thể tốn hơn phần tiết kiệm được |
| Lead tự làm nhiều hơn | Dòng SOLO trong `core.md` |
| Thêm khu vực bị coi là rủi ro | Dòng RISK trong `core.md`, hoặc ghi các đường dẫn cần bảo vệ vào file luật của dự án |
| Model khác | Sửa profile trong Paseo. Quy trình đọc profile mỗi lần chạy |
| Luật riêng cho một dự án | File `AGENTS.md` của dự án đó. Nó được ưu tiên hơn quy trình này |

Sửa file trong repo, rồi chạy lại `python3 install.py apply`.

## Câu hỏi thường gặp

**Có phải dùng đủ mười profile không?** Không. Chỉ cần Lead, Peer và Reviewer là bắt đầu được. Thiếu vai trò nào thì Lead tự làm phần đó, hoặc nói rõ đang thiếu gì.

**Tôi muốn Lead làm một mình thì sao?** Được. Cứ nói trong yêu cầu. Lời bạn đứng trên mọi luật.

**Không cài hook có chạy được không?** Được. Hook chỉ chặn vài hành động bị cấm, phòng khi model quên luật.

**Vì sao Lead không viết code khi làm theo đội?** Ngữ cảnh của Lead dài nhất và thường đắt nhất. Builder có ngữ cảnh ngắn và mới làm cùng việc đó với chi phí thấp hơn.

**Nó có tự push hay deploy không?** Chỉ khi bạn nói rõ trong việc đó.
