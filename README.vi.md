# Paseo Agent Flow

[English](README.md) | Tiếng Việt

Một quy trình làm việc dựng sẵn cho các AI agent lập trình chạy trong [Paseo](https://paseo.sh). Bạn chỉ nói chuyện với một agent là Lead. Việc nhỏ thì Lead tự làm, việc lớn thì giao cho các agent chuyên trách, cho một agent không tham gia viết code kiểm tra lại, rồi báo cáo cho bạn.

Quy trình này được thiết kế để tốn ít quota. Phần luật mà agent nào cũng phải mang chỉ khoảng 3.000 token. Phần còn lại nằm trong các file, chỉ đọc khi cần.

## Cài đặt: để AI của bạn làm

Dán đoạn này vào một agent bất kỳ đang chạy trên máy cài Paseo:

```text
Đọc https://raw.githubusercontent.com/6c696e68/paseo-agent-flow/main/AGENTS.md
rồi cài quy trình này lên máy này. Cho tôi xem kế hoạch trước khi thay đổi bất cứ thứ gì.
```

Agent sẽ tải repo về, cho bạn xem những gì sắp đổi, sao lưu, cài trọn bộ đúng như tác giả đang dùng, rồi kiểm tra kết quả. Muốn gỡ thì chỉ cần một lệnh.

Nếu muốn tự làm:

```bash
git clone https://github.com/6c696e68/paseo-agent-flow && cd paseo-agent-flow
python3 install.py full --dry-run     # xem trước, không ghi gì
python3 install.py full               # sao lưu rồi cài trọn bộ
python3 install.py verify
python3 install.py uninstall          # trả lại như cũ
```

Nếu bạn đã cài một phiên bản cũ hơn, hãy đọc mục [Nâng cấp](docs/guide.vi.md#nâng-cấp) trong hướng dẫn trước khi chạy trình cài đặt.

`full` cài prompt, các playbook, mười profile kèm model của tác giả, mọi hook, các công cụ, file luật chung, Claude Code Mode cho Lead và tự nén ở 250.000 token. Model và file bạn đã có thì được giữ nguyên; thêm `--replace-models` nếu muốn lấy cả model của tác giả. Những thứ máy cần có nằm trong [AGENTS.md](AGENTS.md#1-look). Muốn tự chọn từng phần và model thì dùng `apply`.

Cần có Paseo (đã thử trên bản 0.23.2) và Python 3.9 trở lên.

## Cách hoạt động

Với mỗi yêu cầu, Lead đo quy mô trước, rồi chọn đường rẻ nhất mà vẫn an toàn.

| Đường đi | Khi nào | Diễn ra thế nào |
|---|---|---|
| Solo | Câu hỏi, phân tích thông thường, sửa tối đa 3 file mà một lệnh kiểm tra là đủ chứng minh | Lead tự làm. Không gọi agent khác, không nạp thêm gì |
| Team | Việc lớn hơn, hoặc có nhiều phần độc lập | Lead viết ticket, builder làm, reviewer kiểm, Lead chạy lại lệnh kiểm tra rồi báo cáo |
| Risk | Tiền, đăng nhập, dữ liệu, migration, deploy, ký ứng dụng | Như Team, nhưng dùng builder mạnh hơn và reviewer nghiêm ngặt, bất kể việc lớn hay nhỏ |
| Unattended | Bạn đi vắng | Như Team, thêm bản cam kết, nhật ký quyết định và điều kiện dừng. Câu hỏi chỉ bạn trả lời được thì để lại, phần khác vẫn chạy tiếp |

```mermaid
flowchart LR
  U[Bạn] <--> L[Lead]
  L -- việc nhỏ --> D[Xong và đã kiểm tra]
  L -- quá lớn để đọc --> S[Scout / Scout-analyze]
  L -- cần thông tin trên web --> W[Researcher]
  L -- ticket --> P[Peer / Peer-strong]
  P --> L
  L -- phần thay đổi --> R[Reviewer / Reviewer-strict]
  L -- màn hình đang chạy --> V[Reviewer-ui]
  R -- lỗi --> L
  V -- lỗi --> L
  L -- tài liệu --> Y[Secretary]
  L --> D
```

Các agent không nói chuyện trực tiếp với nhau. Mọi thứ đi qua Lead, dưới dạng một gói tin ngắn có các mục cố định.

## Các vai trò

| Vai trò | Việc | Không được |
|---|---|---|
| Lead | Đo quy mô, chia việc, giao việc, nghiệm thu, báo cáo | Bỏ qua bước kiểm tra với việc rủi ro, tự ý push hoặc deploy |
| Scout | Tìm xem thứ gì nằm ở đâu trong một dự án lớn | Sửa file, đoán nguyên nhân |
| Scout-analyze | Giải thích vì sao hoặc hoạt động thế nào, kèm file và dòng | Sửa file, khẳng định điều chưa đọc |
| Researcher | Tra cứu trên web, kèm nguồn và ngày | Đưa thông tin dự án vào ô tìm kiếm |
| Peer | Làm một ticket | Đụng vào file ngoài ticket |
| Peer-strong | Làm ticket rủi ro, hoặc làm thay sau hai lần lỗi | Như Peer |
| Reviewer | Chấm thay đổi theo luật đã viết, chạy lại lệnh kiểm tra | Sửa file, chặn vì gu cá nhân |
| Reviewer-strict | Như trên, cho việc rủi ro | Như Reviewer |
| Reviewer-ui | Mở màn hình đang chạy và thử | Chấm code, cho qua khi không có bằng chứng |
| Secretary | Tài liệu, file luật, ghi chú | Đụng vào code |

## Vì sao tiết kiệm quota

Số liệu lấy từ một máy Paseo dùng thật: 30 ngày, khoảng 1.000 phiên, khoảng 50.000 lượt gọi model. Cách đo và các giới hạn nằm trong [báo cáo](docs/report.vi.md).

- **Tốn nhất là phiên dài.** 10% phiên lớn nhất chiếm 73% chi phí. Mỗi lượt gọi đều đọc lại toàn bộ cuộc trò chuyện, nên phần cũ bị tính tiền hết lần này đến lần khác.
- **Vì vậy quy trình cắt phiên sớm.** Ticket mới thì dùng builder mới. Agent con vượt 120.000 token thì thay bằng phiên mới thay vì gọi lại. Tính lại nhật ký cũ với giới hạn này thì chi phí giảm 26 đến 32%. Đây là con số ước tính, chưa phải kết quả đo sau khi dùng.
- **Luật chung ngắn, chi tiết đọc khi cần.** Phần luôn phải nạp giảm từ khoảng 7.400 token xuống khoảng 3.000. Lúc đầu là 1.700; phần thêm là các luật buộc builder tự chứng minh kết quả.
- **Ít agent hơn.** 58% phiên do người dùng mở chỉ có tối đa 10 lượt gọi model, nên đường mặc định không gọi thêm agent nào.

Bạn có thể xem số liệu của chính mình bằng `python3 tools/usage_report.py`, nếu có cài plugin paseo-stats.

## Trong repo có gì

| Đường dẫn | Nội dung |
|---|---|
| [AGENTS.md](AGENTS.md) | Hướng dẫn cài viết cho AI đọc, và luật khi sửa repo này |
| [flow/core.md](flow/core.md) | Prompt mà mọi agent đều nhận: luật chung, mỗi vai trò một khối, cách Lead chọn đường |
| [flow/lead.md](flow/lead.md) | Sổ tay của Lead cho đường Team |
| [flow/playbooks/](flow/playbooks) | Các tình huống ít gặp: xử lý sự cố, worktree, chạy khi vắng người, nghiên cứu, bản đồ tính năng |
| [flow/bin/](flow/bin) | `heavy` xếp hàng bộ test, build và trình duyệt theo RAM đo được; `ui-check.py` kiểm tra màn hình; `flow-report.py` cho biết một việc theo đội tốn bao nhiêu; `packet-lint.py` kiểm lint gói tin, chạy bằng tay; `safe-backup` sao chép dữ liệu và file env đi trước lần ghi đầu tiên; `claude-codemode` mở Claude Code với Code Mode bật; `claude-lean` mở Claude Code cho agent con với ngữ cảnh nhỏ hơn |
| [profiles/](profiles) | Mười profile agent, và model tác giả dùng cho từng profile |
| [rules/](rules) | File luật chung và các agent OpenCode chạy cùng quy trình |
| [hooks/](hooks) | Bộ chặn tùy chọn, ép một số luật trong Claude Code, OpenCode và Pi |
| [docs/guide.vi.md](docs/guide.vi.md) | Luật, gói tin, cách tinh chỉnh, câu hỏi thường gặp |
| [docs/report.vi.md](docs/report.vi.md) | Bản phân tích đứng sau thiết kế này |
| [install.py](install.py), [full.py](full.py), [tools/](tools), [tests/](tests) | Script cài đặt, báo cáo sử dụng, bộ test |

## Nên biết

- Với `full`, các agent chạy mà không hỏi xin quyền (`bypassPermissions` trong Claude Code, `auto_accept` trong OpenCode), vì không có ai ngồi xem phiên của agent con. Chỉ cài trên máy và dự án mà bạn chấp nhận điều đó.
- Các prompt viết bằng tiếng Anh để model nào cũng làm theo tốt. Agent vẫn trả lời bằng ngôn ngữ của bạn.
- Phiên đang chạy vẫn giữ prompt cũ. Cài xong hãy mở phiên mới.
- Script cài đặt không bao giờ đổi model của profile bạn đã có.
- Model yếu có thể không theo đúng định dạng gói tin. Lead kiểm tra kết quả, không chấm định dạng.
- Đây là dự án cộng đồng, không thuộc Paseo.

Giấy phép MIT.
