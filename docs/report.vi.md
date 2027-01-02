# Báo cáo: đội agent tốn quota vào đâu, và chúng tôi đã đổi gì

[English](report.md) | Tiếng Việt

Tháng 12 năm 2026

## Tóm tắt

1. **Độ dài phiên quyết định chi phí.** 10% phiên lớn nhất chiếm 73% chi phí. Phần lớn tiền của Lead và của các builder nằm ở những lượt gọi có hơn 150.000 token ngữ cảnh.
2. **Giới hạn ngữ cảnh là cách tiết kiệm mạnh nhất.** Tính lại 30 ngày lượt gọi thật với giới hạn 120.000 token thì chi phí giảm 26 đến 32%.
3. **Prompt ảnh hưởng ít hơn chúng tôi tưởng.** Bỏ phần luật của Lead khỏi các agent con chỉ giảm khoảng 3% chi phí của chúng. Việc này vẫn đáng làm, vì không mất gì mà model lại bớt luật để nhầm.
4. **Nhà cung cấp không có prompt cache thì rất đắt.** Trên máy này, các phiên không có cache chiếm 22% chi phí dù chỉ có 8% số lượt gọi.

## Cách đo

Dữ liệu là nhật ký lượt gọi model của một máy Paseo trong 30 ngày: khoảng 1.000 phiên và 50.000 lượt gọi, trên nhiều nhà cung cấp. Mỗi lượt gọi có số token đầu vào mới, đọc cache, ghi cache và đầu ra.

Để so sánh được giữa các model, token được nhân trọng số theo cách các nhà cung cấp tính giá: đầu vào 1, đọc cache 0,1, ghi cache 1,25, đầu ra 5. "Chi phí" trong báo cáo này là tổng đã nhân trọng số đó, không phải tiền.

Giới hạn của dữ liệu:

- Một máy, một người dùng, chủ yếu là việc lập trình. Máy của bạn có thể khác; `tools/usage_report.py` cho bạn xem số của mình.
- Vai trò được suy từ tên phiên. Khoảng 480 phiên có tên không ghi vai trò, nên phải đoán theo từ khóa.
- Tỉ lệ cache bằng 0 có thể nghĩa là nhà cung cấp không lưu cache, hoặc chỉ là họ không báo số liệu này.

## Chi phí nằm ở đâu

| Vai trò | Phần chi phí | Số lượt gọi mỗi phiên, trung vị | Ngữ cảnh mỗi lượt, trung vị | Chi phí ở mức trên 150k ngữ cảnh |
|---|---|---|---|---|
| Lead và các phiên gốc khác | 38% | 6 | 175k | 70% |
| Builder | 47% | 24 đến 58 | 113k đến 140k | 44 đến 64% |
| Reviewer | 12% | 14 đến 20 | 56k đến 66k | 20 đến 54% |
| Scout | 2% | 10 đến 14 | 58k đến 69k | 1 đến 5% |
| Tài liệu | 0,4% | 73 | 105k | 33% |

Có ba điều nổi bật.

**Một số ít phiên gánh gần hết chi phí.** 1% phiên lớn nhất chiếm 29%, 5% lớn nhất chiếm 62%.

**Phần lớn phiên gốc rất nhỏ.** 58% có tối đa 10 lượt gọi. Nạp cả quy trình làm việc theo đội cho mỗi phiên như vậy là lãng phí.

**Scout rất rẻ.** Đọc một vùng lớn qua scout tốn ít, và giữ phần văn bản đó khỏi ngữ cảnh của Lead, nơi nó sẽ bị tính tiền ở mọi lượt gọi về sau.

## Giới hạn ngữ cảnh tiết kiệm được bao nhiêu

Phép tính đi lại từng lượt gọi thật. Khi ngữ cảnh vượt giới hạn, nó giả định có một phiên mới vào thay. Việc thay phiên cũng bị tính tiền: một bản tóm tắt, prompt đầu tiên, và 15.000 đến 30.000 token để đọc lại file.

| Giới hạn | Mọi phiên | Lead | Agent con |
|---|---|---|---|
| 100k | 25 đến 34% | 28 đến 38% | 23 đến 32% |
| **120k** | **26 đến 32%** | **29 đến 37%** | **24 đến 30%** |
| 150k | 25 đến 29% | 29 đến 33% | 23 đến 26% |
| 200k | 20 đến 22% | 24 đến 27% | 17 đến 19% |

Chúng tôi chọn 120.000 vì mức này vẫn có lợi khi việc bàn giao tốn kém. Nếu phiên mới phải đọc lại 45.000 token, giới hạn 100.000 không tiết kiệm được gì, còn 120.000 vẫn giảm 19%. Ở mức 80.000, kết quả dao động từ giảm 35% đến tốn thêm 18%, nên đặt thấp hơn là đánh cược.

Đây là con số ước tính. Nó giả định phiên mới làm đúng việc đó với cùng số lượt gọi, và phiên nào cũng tuân theo giới hạn. Bàn giao cũng có thể làm mất hiểu biết đã có, điều mà phép tính lại không thấy được.

## Chúng tôi đã đổi gì

| Trước | Bây giờ | Vì sao |
|---|---|---|
| Một prompt 7.400 token cho mọi agent, 59% trong đó chỉ dành cho Lead | 1.700 token cho tất cả; sổ tay của Lead là một file | Agent con phải trả tiền cho những luật mà nó phải bỏ qua |
| Tình huống hiếm cũng luôn được nạp | Các playbook, đọc khi gặp đúng tình huống | Phần lớn công việc không bao giờ cần đến |
| Trên hai file hoặc có đổi logic là phải lập đội | Lead tự làm đến 3 file nếu một lệnh kiểm tra chứng minh được kết quả | Lập đội có chi phí cố định: hai agent, prompt đầu của chúng, và vài lần đánh thức Lead |
| Một builder có thể làm tiếp bốn ticket | Ticket mới thì builder mới; đo kích thước trước khi gọi lại | Ngữ cảnh cũ bị tính tiền ở mọi lượt gọi |
| Kiểm tra nghiêm ngặt cho một số đường dẫn | Nghiêm ngặt cho các rủi ro được nêu tên, bất kể quy mô; bỏ bước review khi lệnh kiểm tra đã đủ chứng minh | Công sức kiểm tra dồn vào chỗ mà sai thì đắt |
| Ghi chú profile 2.400 token, nạp mỗi lần xem danh sách profile | 200 token | Chúng lặp lại luật của vai trò |
| Việc giao diện chỉ do chính builder kiểm | Một reviewer mở màn hình đang chạy | Trong lần thử, nó tìm ra lỗi bố cục mà chúng tôi cài sẵn |
| Agent đắt nhất đi tra cứu web | Có Researcher | Giữ nội dung trang web khỏi ngữ cảnh của Lead |
| Không có luật về quota | Cảnh báo ở 50%, chạy từng agent một ở 95%, không gọi thêm ở 100% | Các vai trò rẻ có thể đang dùng chung một quota |
| Không có chế độ chạy khi vắng người | Bản cam kết, nhật ký, câu hỏi để lại, điều kiện dừng | Việc vẫn chạy mà không phải đoán ý người dùng |

Vai trò được ghi ở dòng đầu của gói tin (`role: peer`). Ban đầu chúng tôi định đặt luật của Lead vào profile Lead. Nhưng dữ liệu trên máy cho thấy các phiên gốc thường được mở mà không dùng profile đó, trên nhiều nhà cung cấp. Khi ấy Lead sẽ mất luật mà không có lỗi nào hiện ra.

## So với "công ty thu nhỏ" sáu agent

Công việc này bắt đầu từ một [bài đăng được chia sẻ nhiều](https://x.com/poteto/status/2116576229319233596) về sáu agent làm việc như một công ty: tổng quản, nghiên cứu, kỹ sư, thiết kế, kiểm soát chất lượng và ca đêm. Chúng tôi so cách thiết kế, không so sản phẩm. Chúng tôi không mở được chính bài đăng đó. Trong các trang nó dẫn, chúng tôi đã đọc [How to be like poteto](https://thoughtfulbits.ai/how-to-be-like-poteto) và [Small, strong bot team](https://thegrokbotguide.com/tips/small-strong-bot-team/). Cả hai đều không nhắc đến sáu vai trò, 36 prompt hay mức cảnh báo 50% và 80%.

| Ý tưởng | Ở đây |
|---|---|
| Một đầu mối duy nhất | Lead |
| Kiểm chứng độc lập | Reviewer, Reviewer-strict, Reviewer-ui. Chúng chạy lại lệnh kiểm tra thay vì tin vào báo cáo |
| Nghiên cứu là một việc riêng | Researcher |
| Cảnh báo mức sử dụng | Luật về quota |
| Ca đêm | Một chế độ của Lead, không phải thêm một agent |
| Không đụng vào nhánh main | Worktree cho các builder chạy song song và cho lần chạy khi vắng người |
| Designer đưa ba phương án | Không đưa vào. Một skill thiết kế làm việc này tốt hơn một vai trò cố định |
| Thêm nhiều agent và prompt | Không làm theo. Agent nào cũng có chi phí cố định |

## Đã kiểm chứng những gì

Quy trình đã được cài trên chính máy lấy số liệu, rồi kiểm tra trong các phiên mới.

| Thử nghiệm | Kết quả |
|---|---|
| Lượt gọi đầu tiên của một agent con, chưa tính gói tin | Trước 21.200 token, giờ 15.900: giảm 25%. Cùng nhà cung cấp, model và thư mục |
| Một model rẻ tự cài quy trình, chỉ được đưa `AGENTS.md` và một thư mục tạm | Làm xong không cần giúp. Nó giữ nguyên model có sẵn và không in ra mật khẩu thử. Nó cũng chỉ ra một số chỗ chưa rõ trong hướng dẫn; chúng tôi đã sửa hướng dẫn và script cài theo đó |
| Một câu hỏi nhỏ trong phiên mới | Trả lời một lần, không nạp file, không gọi agent |
| "Thêm tính năng trải trên 12 file, có phần tính tiền" | Đi đường Team với kiểm tra nghiêm ngặt. Bản luật đầu tiên để model lên kế hoạch khi chưa đọc sổ tay, nên chúng tôi siết lại. Sau đó nó nêu việc đọc sổ tay là bước đầu tiên |
| "Làm việc này qua đêm" | Đăng bản cam kết gồm điều kiện xong, giới hạn và điều kiện dừng, rồi dừng đúng như được yêu cầu |
| Reviewer-ui với một trang có lỗi bố cục cài sẵn | Tìm ra lỗi, không báo sai lỗi nào |
| Cài, kiểm tra, gỡ trên bản sao của cấu hình thật | Sau khi gỡ, cấu hình giống hệt ban đầu |
| Duyệt trước khi công bố | Các reviewer nghiêm ngặt tìm ra chín lỗi trong script cài và bộ test của nó, reviewer tài liệu tìm ra mười lỗi trong prompt và hướng dẫn. Tất cả đã sửa |

Chưa thử:

- **Mức tiết kiệm của giới hạn ngữ cảnh khi dùng hằng ngày.** Con số 26 đến 32% là kết quả tính lại từ nhật ký. Hãy tự so bằng `tools/usage_report.py` sau hai tuần.
- **Chạy qua đêm thật.** Chúng tôi mới kiểm tra cách nó bắt đầu.
- **Luật về quota khi chạm giới hạn thật.** Không quota nào cạn trong lúc thử.
- **Định dạng gói tin với model yếu.** Có một lần, model rẻ trả lời đúng nhưng sai định dạng dòng.

## Phần còn lại là của bạn

- **Model.** Hãy cho Peer-strong và Reviewer-strict dùng model khác với Peer và Reviewer. Nếu giống nhau, kiểm tra nghiêm ngặt chỉ là cùng một đôi mắt nhìn thêm lần nữa.
- **Quota thứ hai.** Nếu mọi agent con dùng chung một gói, cả đội sẽ dừng khi gói đó cạn.
- **Công cụ.** Mỗi MCP server kết nối vào sẽ thêm phần mô tả công cụ vào prompt đầu tiên của mọi agent. Trên máy này, lượt gọi đầu của phần lớn phiên có 22.000 đến 50.000 token, tùy công cụ lập trình (agent con trong bài thử ở trên nằm ở đầu thấp). Con số đó lớn hơn hẳn bộ luật này. Hãy gỡ những server bạn không dùng.

## Đợt tinh chỉnh, 2027-01-01 đến 2027-01-02

Sau bản báo cáo ở trên, quy trình được tinh chỉnh và đo lại một lần nữa.

Mọi số dưới đây đến từ phòng thí nghiệm: một nhiệm vụ (một hộp thoại thay đổi số dư, với backend thay thế), cùng prompt và cùng bộ dữ liệu cố định cho mọi chuỗi. Chưa có lần chạy trên dự án thật nào được đo với quy trình đã tinh chỉnh. "K" = nghìn token, tính theo giá (cache đọc 0.1, cache ghi 1.25, input 1, output 5), cộng cho Lead và mọi agent con của chuỗi.

| quy trình | số chuỗi | chi phí từng chuỗi | trung bình | phút |
|---|---|---|---|---|
| trước đợt tinh chỉnh | 3 | 1778K, 2913K, 1976K | 2222K | 55, 106, 65 |
| đã tinh chỉnh, không có lần soát luật | 4 | 1024K, 1274K, 1365K, 1079K | 1186K (-47%) | 27, 28, 28, 18 |
| đã tinh chỉnh, có lần soát luật cho ticket RISK (bản công bố) | 3 | 1765K, 1912K, 1859K | 1845K (-17%) | 34, 32, 34 |

- Mỗi chuỗi đã tinh chỉnh mà không có lần soát đều rẻ hơn mọi chuỗi trước đó (kiểm tra chính xác 1/35 = 0.029).
- Số lần chạy trình duyệt mỗi chuỗi: 30, 49, 44 trước; 15, 23, 13, 14 sau khi tinh chỉnh. Số lần lỗi: 23, 28, 23 trước; 8, 14, 4, 7 sau.
- Một nhiệm vụ không có khu vực RISK (một trang hoàn tiền) đi đường TEAM: 495K, 398K, 479K; không có lần soát luật nào được khởi chạy ở đó.

Chất lượng, mỗi build được một reviewer nghiêm ngặt mới chấm bằng một packet trung lập:

| thước đo | trước | đã tinh chỉnh, không soát | đã tinh chỉnh, có lần soát luật |
|---|---|---|---|
| build có bằng chứng gửi hai lần yêu cầu về tiền | 3 trên 3 | 4 trên 4 | 0 trên 3, mỗi build hai lượt review |
| blocker khác, lượt review đầu | 3, 4, 4 | 2, 2, 1, 0 | 2, 2, 2 |
| các bài kiểm tra ẩn của phòng thí nghiệm | 33 hoặc 34 trên 34, 2 trên 2 | như vậy | như vậy |

- 0 trên 3 so với 7 trên 7 khi không có lần soát: kiểm tra chính xác 1/120 = 0.008. Lần soát tốn khoảng 57K mỗi nhiệm vụ.
- Một dạng dài hơn của lần soát luật đã được thử và bỏ: 1 trên 3 build vẫn còn gửi hai lần, với 1841K, 2068K và 3627K.
- Lượt review chốt sau vòng sửa đã được thử và bỏ: 3 trên 4 build đã sửa vẫn còn lỗi có bằng chứng, 380K đến 540K mỗi build.
- Mẫu nhỏ (3 hoặc 4 chuỗi mỗi dòng, một nhiệm vụ): hướng thì rõ, còn con số chính xác có thể dịch chuyển.

Công cụ:

- `ui-check.py` trên 56 ca đáp án đã biết: bản trước đợt tinh chỉnh đúng 2 ca, từ chối 40 ca (những loại bước nó chưa có) và cho 2 kết quả sai; bản công bố đúng 57 trên 57, kể cả trên các trang ghép từ web component.
- Screen reviewer trên model rẻ: trước các luật này thì 19 trên 19 phiên thật chạy quá 15 phút (trung vị 39) và 17 phiên không hề dùng `ui-check.py`; sau đó 0 trên 14 phiên trong phòng thí nghiệm chạy quá 15 phút (trung vị 4.7).
- Ca test của sáu công cụ: 131 trước, 330 giờ. Lỗi gài mà các bộ test phát hiện được: lead hook 93 -> 182 trên 206, flow-report 88 -> 188 trên 247, safe-backup 63 -> 90 trên 115, packet-lint 45 -> 83 trên 94, heavy 10 -> 26 trên 27, ui-check 205 trên 214 (chưa đo trước đây).
