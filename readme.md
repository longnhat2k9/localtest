# 📝 Web Thi Online trong mạng LAN (Local)

Hệ thống tổ chức thi trực tuyến cho trường học, lớp học và các kỳ kiểm tra nội bộ. Ứng dụng viết bằng **Python (Flask)**, lưu dữ liệu bằng **SQLite**, chạy trên một máy chủ trong mạng LAN để học sinh làm bài qua trình duyệt. Không cần cài gì trên máy học sinh và **không cần internet khi thi**.

## Mục lục

- [Tính năng](#-tính-năng)
- [Công nghệ](#️-công-nghệ)
- [Cấu trúc dự án](#-cấu-trúc-dự-án)
- [Cài đặt](#-cài-đặt)
- [Sử dụng trong mạng LAN](#-sử-dụng-trong-mạng-lan)
- [Hướng dẫn cho giáo viên](#-hướng-dẫn-cho-giáo-viên-admin)
- [Hướng dẫn cho học sinh](#-hướng-dẫn-cho-học-sinh)
- [Định dạng đề thi](#-định-dạng-đề-thi)
- [Cách chấm điểm](#-cách-chấm-điểm)
- [Sự cố khi đang thi](#-sự-cố-khi-đang-thi)
- [Dữ liệu, sao lưu, cập nhật](#-dữ-liệu-sao-lưu-và-cập-nhật)
- [Cấu hình](#️-cấu-hình)
- [Bảo mật](#-bảo-mật)
- [Xử lý lỗi thường gặp](#-xử-lý-lỗi-thường-gặp)

## ✨ Tính năng

### Giáo viên (Admin)

- **Đề thi:** tải lên từ file `.js`, soạn thủ công, sửa, tải về, in đề (có hoặc không có đáp án), xóa.
- **Ba dạng câu hỏi:** trắc nghiệm, điền đáp án, đúng/sai 4 ý theo kiểu THPTQG.
- **Phân phối đề:** theo lớp, theo kỳ thi hoặc công khai.
- **Điều khiển:** kết thúc hoặc mở lại bài thi, ẩn hoặc hiện đáp án.
- **Sửa đáp án và chấm lại** tự động toàn bộ bài đã nộp.
- **Kết quả:** xem từng bài làm, điểm trung bình, xuất CSV, xóa bài làm.
- **Học sinh:** thêm từng người hoặc hàng loạt, duyệt đăng ký, đổi mật khẩu, xóa, theo dõi ai đang online và đang làm bài nào.
- **Lớp và kỳ thi:** tạo, quản lý thành viên, đóng, mở lại, xóa.
- **Lưu trữ:** mục riêng cho bài thi đã kết thúc, lớp đã đóng, kỳ thi đã đóng.
- **Thư viện ảnh** dùng trong câu hỏi.
- **Nhiều quản trị viên**, hệ thống luôn giữ ít nhất một.

### Học sinh

- Tự đăng ký và chờ duyệt.
- Làm bài với đồng hồ đếm ngược, bảng chuyển nhanh giữa các câu.
- Bài làm được **tự động lưu**; thoát ra vào lại vẫn làm tiếp được.
- Được làm lại nhiều lần khi bài thi còn mở.
- Xem lại bài làm, điểm và đáp án (nếu giáo viên cho phép).
- Mục lưu trữ cho các bài đã kết thúc.
- Đổi mật khẩu.

### Ổn định khi thi

- Nộp bài lúc server không phản hồi: trang giữ nguyên bài, chờ và tự gửi lại.
- Server tắt rồi bật lại: tự **bù giờ** cho các bài đang làm.

## 🛠️ Công nghệ

| Thành phần | Vai trò |
|---|---|
| Python, Flask, Jinja2 | Máy chủ web và giao diện |
| Waitress (không bắt buộc) | Máy chủ WSGI đa luồng |
| SQLite (chế độ WAL) | Cơ sở dữ liệu |
| HTML, CSS, JavaScript | Giao diện phía trình duyệt |
| Marked.js | Hiển thị Markdown |
| MathJax | Hiển thị công thức toán |
| DOMPurify | Làm sạch HTML |

## 📂 Cấu trúc dự án

```text
localtest/
├── app.py                    # Toàn bộ ứng dụng (route, chấm điểm, giao diện)
├── backup.py                 # Script sao lưu cơ sở dữ liệu
├── chay.bat                  # Khởi chạy nhanh trên Windows
├── readme.md
├── .gitignore
└── static/
    ├── marked.min.js
    ├── purify.min.js
    ├── tex-svg.js            # MathJax
    └── mathjax-newcm-font/   # Phông MathJax dùng khi không có internet
```

Các file được tạo khi chạy: `exam.db`, `exam.db-wal`, `exam.db-shm`, `secret.key` và thư mục `backup/`.

## 🚀 Cài đặt

### Yêu cầu

- Python 3 và `pip`.
- Windows, Linux hoặc macOS.
- Trình duyệt hiện đại trên máy học sinh (Chrome, Edge, Firefox, Safari).

### Tải mã nguồn

```bash
git clone https://github.com/longnhat2k9/localtest.git
cd localtest
```

### Windows

```cmd
pip install flask waitress
python app.py
```

Hoặc chạy `chay.bat`. File này đang cố định thư mục `D:\localtest`, hãy sửa dòng `cd /d` nếu bạn đặt dự án ở nơi khác.

### Debian / Ubuntu

Các bản mới không cho `pip` cài thẳng vào hệ thống, nên dùng môi trường ảo:

```bash
sudo apt install python3 python3-venv
python3 -m venv .venv
.venv/bin/pip install flask waitress
.venv/bin/python app.py
```

`waitress` không bắt buộc, nhưng nên cài khi nhiều học sinh thi cùng lúc. Nếu không có, ứng dụng dùng máy chủ sẵn của Flask.

### Tự chạy khi khởi động máy (Linux, systemd)

Tạo file `/etc/systemd/system/thionline.service`, thay `TEN_USER` và đường dẫn:

```ini
[Unit]
Description=Web thi online
After=network.target

[Service]
User=TEN_USER
WorkingDirectory=/home/TEN_USER/localtest
ExecStart=/home/TEN_USER/localtest/.venv/bin/python app.py
Restart=always

[Install]
WantedBy=multi-user.target
```

```bash
sudo systemctl daemon-reload
sudo systemctl enable --now thionline
journalctl -u thionline -f      # xem log
```

### Đăng nhập lần đầu

Truy cập `http://localhost:8000`.

| Tên đăng nhập | Mật khẩu |
|---|---|
| `admin` | `admin` |

> ⚠️ Hãy đổi mật khẩu ngay sau lần đăng nhập đầu tiên.

## 🌐 Sử dụng trong mạng LAN

1. Chạy ứng dụng trên máy chủ. Màn hình sẽ in địa chỉ dành cho học sinh.
2. Cho phép cổng `8000` trên tường lửa nếu cần (ví dụ `sudo ufw allow 8000/tcp`).
3. Máy học sinh kết nối cùng mạng.
4. Học sinh mở `http://IP_MAY_CHU:8000`, ví dụ `http://192.168.1.100:8000`.

Nên đặt IP tĩnh cho máy chủ để địa chỉ không đổi, và tắt chế độ ngủ trong lúc thi.

## 👨‍🏫 Hướng dẫn cho giáo viên (Admin)

### Quy trình nhanh

1. **Học sinh:** thêm tài khoản hoặc duyệt đăng ký.
2. **Lớp / Kì thi:** tạo nhóm và thêm học sinh.
3. **Bài thi:** tải lên hoặc soạn đề.
4. **Gán:** chọn lớp, kỳ thi hoặc công khai. Đề chưa gán thì học sinh không thấy.
5. Theo dõi ở trang **Học sinh** và **Kết quả**.
6. Bấm **Kết thúc thi** khi hết đợt.

### Tài khoản học sinh

- Thêm hàng loạt, mỗi dòng một người: `Họ tên, tên đăng nhập, mật khẩu`.
- Tên đăng nhập dài 2–32 ký tự, gồm chữ không dấu, số và `_ . @ -`. Mật khẩu ít nhất 3 ký tự.
- Yêu cầu đăng ký tự hủy sau **30 phút** nếu không được duyệt.
- Thêm thành viên vào nhóm bằng cách chọn từ danh sách, dán tên đăng nhập, lấy từ nhóm khác hoặc thêm tất cả.
- **Xóa học sinh sẽ xóa cả bài làm của em đó.**

### Đề thi

- **Tải file mẫu**, đưa cho công cụ AI cùng đề gốc để chuyển đổi, rồi tải file `.js` kết quả lên.
- Hoặc chọn **Tạo đề thủ công**.
- Khi đã có người làm, **không sửa được nội dung đề**, chỉ sửa được đáp án (và thang điểm câu đúng/sai). Điểm các bài đã nộp được chấm lại.
- **Xóa bài thi sẽ xóa toàn bộ bài làm của bài đó.**

### Ảnh trong câu hỏi

- Trong trình soạn đề: bấm **Chèn ảnh** hoặc dán bằng `Ctrl+V`.
- Trang **Ảnh**: tải lên nhiều ảnh, chép mã Markdown để dùng.
- Hỗ trợ PNG, JPG, GIF, WEBP, SVG, tối đa **4 MB** mỗi ảnh.
- Đổi cỡ ảnh: `<img src="/img/ID" width="300">`.
- Với đề do AI chuyển đổi, chỗ có hình được ghi `[HÌNH 1]`, `[HÌNH 2]`… để bạn dán ảnh thật vào.
- File `.js` tải về có nhúng sẵn ảnh, chia sẻ được sang máy khác.

### Kết thúc bài thi, đóng lớp, đóng kỳ thi

| Thao tác | Tác dụng |
|---|---|
| Kết thúc thi | Không ai bắt đầu lượt mới; người đang làm vẫn làm tiếp |
| Mở lại | Cho phép thi trở lại |
| Đóng lớp / Đóng kì thi | Chuyển nhóm vào Lưu trữ. Bài chỉ giao qua nhóm đã đóng thì học sinh không bắt đầu lượt mới được |

- Bài đã kết thúc vào mục **Lưu trữ** khi không còn ai làm dở.
- Bài **công khai**, hoặc còn giao cho một nhóm đang mở mà học sinh tham gia, không bị ảnh hưởng khi đóng nhóm khác.

### Đáp án

Nút **Ẩn đáp án / Hiện đáp án** quyết định học sinh có xem được đáp án và kết quả từng câu sau khi nộp hay không. Điểm tổng vẫn hiển thị.

## 🎓 Hướng dẫn cho học sinh

1. Đăng ký tài khoản (nếu chưa có) và báo giáo viên duyệt trong 30 phút.
2. Đăng nhập, chọn bài ở mục **Đang diễn ra**, bấm **Bắt đầu làm bài**.
3. Làm bài. Dòng **Đã lưu** cho biết bài đã được ghi lên server.
4. Bấm **Nộp bài**. Hết giờ, trang tự nộp.
5. Xem lại bài trong trang chi tiết bài thi.

Xem được đề bài sau khi đã nộp ít nhất một lần, hoặc khi giáo viên đã kết thúc bài thi.

## 📋 Định dạng đề thi

File `.js` (mã hóa UTF-8, tối đa 25 MB) có dạng `const EXAM = { ... };`. Phần trong `{ }` phải là **JSON hợp lệ**.

```js
const EXAM = {
  "title": "Đề kiểm tra mẫu",
  "duration": 45,
  "sections": [
    { "id": 1, "name": "Trắc nghiệm" },
    { "id": 2, "name": "Đúng sai" },
    { "id": 3, "name": "Trả lời ngắn" }
  ],
  "passages": [
    { "id": "p1", "text": "Tom has a cat. The cat is black." }
  ],
  "questions": [
    { "section": 1, "order": 1, "type": "mcq", "points": 0.25, "passage": "p1",
      "content": "What color is the cat?",
      "options": ["White", "Black", "Brown"], "answer": "B" },

    { "section": 2, "order": 1, "type": "tf",
      "content": "Xét hàm số $y = x^2 - 2x$.",
      "options": ["Xác định với mọi số thực $x$.", "Đồ thị đi qua điểm $(1;1)$.",
                  "Đỉnh là $(1;-1)$.", "Đồng biến trên $(-\\infty;1)$."],
      "answer": ["Đ", "S", "Đ", "S"],
      "scale": [0.1, 0.25, 0.5, 1] },

    { "section": 3, "order": 1, "type": "fill", "points": 0.5,
      "content": "Rút gọn phân số $\\frac{6}{8}$.",
      "answer_type": "fraction", "answer": "3/4" }
  ]
};
```

### Các trường chung

| Trường | Bắt buộc | Ý nghĩa |
|---|---|---|
| `title` | Có | Tên bài thi |
| `duration` | Có | Thời gian làm bài (phút) |
| `sections` | Không | Danh sách phần; bỏ qua nếu đề chỉ có một phần |
| `passages` | Không | Đoạn văn dùng chung cho nhiều câu |
| `questions` | Có | Danh sách câu hỏi |

### Các trường của câu hỏi

| Trường | Ý nghĩa |
|---|---|
| `type` | `mcq`, `tf` hoặc `fill` |
| `content` | Nội dung câu hỏi |
| `section` | Mã phần |
| `order` | Số thứ tự trong phần, không được trùng; bỏ trống sẽ tự đánh số |
| `points` | Điểm, mặc định 1 |
| `passage` | Mã đoạn văn |

### Theo từng dạng

| Dạng | `options` | `answer` | Trường thêm |
|---|---|---|---|
| `mcq` | 2–26 phương án, không ghi sẵn `A.` `B.` | Chữ cái đúng, ví dụ `"B"` | |
| `tf` | Đúng 4 nhận định | 4 giá trị `"Đ"` / `"S"` | `scale`: điểm khi đúng 1, 2, 3, 4 ý |
| `fill` | | Đáp án đúng | `answer_type`: `number`, `fraction`, `text` |

Với `text`, `answer` có thể là mảng nhiều đáp án được chấp nhận.

### Markdown và công thức

- Nội dung, phương án và đoạn văn hỗ trợ **Markdown**.
- Công thức viết bằng LaTeX: `$...$` (trong dòng), `$$...$$` (riêng dòng).
- Trong JSON, dấu `\` phải viết gấp đôi: `"$\\frac{1}{2}$"`, `"$\\mathbb{R}$"`.
- Xuống dòng trong chuỗi viết là `\n`.

## 🧮 Cách chấm điểm

- **Trắc nghiệm:** chọn đúng được trọn điểm, sai hoặc bỏ trống được 0.
- **Đúng/Sai:** tính theo số ý đúng, mặc định **0,1 – 0,25 – 0,5 – 1** điểm. Ý bỏ trống tính là không đúng. Điểm tối đa là số cuối của `scale`. Nếu không khai báo `scale`, thang mặc định được nhân với `points`.
- **Điền số:** chấp nhận dấu phẩy hoặc dấu chấm thập phân (`3,5` = `3.5` = `3.50`).
- **Điền phân số:** so sánh theo giá trị (`6/8` = `3/4`).
- **Điền chữ:** không phân biệt hoa thường, bỏ qua khoảng trắng thừa.

## 🔌 Sự cố khi đang thi

| Tình huống | Hệ thống xử lý |
|---|---|
| Học sinh đóng tab, tải lại trang | Vào lại và làm tiếp từ bản đã lưu; đồng hồ vẫn chạy |
| Nộp bài khi server không phản hồi | Hiện màn hình chờ, thử gửi lại mỗi 3 giây |
| Server tắt rồi bật lại | Bài đang làm được cộng thêm thời gian server tắt |
| Chỉ máy học sinh mất mạng | **Không bù giờ**; quá hạn hơn 30 giây thì chấm theo bản lưu cuối |

Lưu ý:

- Dặn học sinh **không tải lại hoặc đóng trang** khi đang mất kết nối, vì những câu chưa gửi được sẽ mất.
- Bù giờ áp dụng khi server gián đoạn từ khoảng 10 giây trở lên. Máy chủ bị ngủ (sleep) mà ứng dụng không khởi động lại thì không được bù.

## 💾 Dữ liệu, sao lưu và cập nhật

| File | Nội dung |
|---|---|
| `exam.db` | Tài khoản, lớp, đề thi, ảnh, bài làm, kết quả |
| `secret.key` | Khóa phiên đăng nhập |

### Sao lưu

```bash
python backup.py
```

Bản sao được tạo trong thư mục `backup/` với tên có ngày giờ, chạy được cả khi server đang hoạt động. Script luôn sao lưu `exam.db` nằm cạnh nó, kể cả khi bạn đã đặt `EXAM_DB` khác. Nên chép bản sao ra ổ đĩa hoặc máy khác.

### Khôi phục

1. Tắt server.
2. Cất `exam.db`, `exam.db-wal`, `exam.db-shm` hiện tại sang nơi khác.
3. Chép bản sao lưu vào thư mục dự án và đổi tên thành `exam.db`.
4. Khởi động lại.

### Cập nhật phiên bản

1. Chọn lúc không có ai đang thi.
2. Sao lưu cơ sở dữ liệu.
3. Tắt server, chép mã mới (cả `app.py` và `static/`).
4. Giữ nguyên `exam.db` và `secret.key`.
5. Khởi động lại. Cấu trúc cơ sở dữ liệu được tự nâng cấp.

## ⚙️ Cấu hình

| Biến môi trường | Mặc định | Ý nghĩa |
|---|---|---|
| `PORT` | `8000` | Cổng web |
| `EXAM_DB` | `exam.db` cạnh `app.py` | Đường dẫn cơ sở dữ liệu |

```cmd
set PORT=8080
python app.py
```

```bash
PORT=8080 .venv/bin/python app.py
```

## 🔒 Bảo mật

- Đổi mật khẩu `admin` mặc định ngay.
- Không chia sẻ `secret.key`, `exam.db` và thư mục `backup/`; không đưa chúng lên Git.
- Ứng dụng chạy bằng HTTP, chỉ phù hợp **mạng LAN tin cậy**. Không mở thẳng ra internet; nếu cần, phải đặt sau reverse proxy có HTTPS và rà soát bảo mật.
- Mật khẩu được lưu dạng băm (PBKDF2-SHA256), các form có mã chống CSRF.
- Phiên đăng nhập kéo dài tối đa 7 ngày; hãy đăng xuất trên máy dùng chung.

## 🩺 Xử lý lỗi thường gặp

| Lỗi | Cách xử lý |
|---|---|
| Máy học sinh không vào được | Kiểm tra cùng mạng, đúng IP, tường lửa; một số Wi-Fi chặn các máy thấy nhau |
| Cổng 8000 đã được dùng | Tắt chương trình đang chiếm cổng hoặc đặt `PORT` khác |
| Công thức không hiển thị | Kiểm tra đã chép đủ thư mục `static/` và đã viết `\\` trong file `.js` |
| Tải đề báo lỗi JSON | Kiểm tra dấu nháy kép, dấu phẩy thừa, dấu `\` chưa viết đôi ở dòng được báo |
| Học sinh không thấy bài | Đề chưa gán, học sinh chưa vào nhóm, hoặc bài đang ở mục Lưu trữ |
| "Phiên đã hết hạn" | Tải lại trang hoặc đăng nhập lại |

## 📜 License

Dự án được phát triển phục vụ mục đích học tập và tổ chức thi trực tuyến.
Vui lòng liên hệ tác giả nếu muốn sử dụng hoặc phát triển dự án cho mục đích khác.

---

<p align="center">Made with ❤️ using Python &amp; Flask</p>