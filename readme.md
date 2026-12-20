# 📝 Web Thi Trực Tuyến

**Web Thi Trực Tuyến** là hệ thống tổ chức và quản lý thi trực tuyến
dành cho trường học, lớp học hoặc các kỳ kiểm tra nội bộ. Ứng dụng được
xây dựng bằng **Python Flask** và **SQLite**, có thể triển khai trong
mạng LAN để nhiều học sinh truy cập và làm bài thi cùng lúc.

## ✨ Tính năng nổi bật

### 👨‍💼 Dành cho quản trị viên (Admin)

-   **Quản lý tài khoản:** Thêm, sửa đổi mật khẩu và xóa tài khoản học
    sinh.
-   **Quản lý đăng ký:** Duyệt hoặc từ chối yêu cầu đăng ký tài khoản.
-   **Quản lý lớp học:** Tạo lớp, thêm hoặc xóa thành viên.
-   **Quản lý kỳ thi:** Tạo, chỉnh sửa, phân phối và kết thúc bài thi.
-   **Phân quyền bài thi:** Phân phối đề thi theo lớp, kỳ thi hoặc công
    khai.
-   **Quản lý kết quả:** Theo dõi điểm số, lịch sử làm bài và xuất kết
    quả ra file CSV.
-   **Quản lý quản trị viên:** Thêm và quản lý tài khoản Admin.

### 🎓 Dành cho học sinh (Student)

-   Đăng ký tài khoản và chờ quản trị viên phê duyệt.
-   Đăng nhập và xem danh sách bài thi được phân phối.
-   Làm bài thi trực tuyến với đồng hồ đếm ngược.
-   Hỗ trợ câu hỏi trắc nghiệm và điền đáp án.
-   Tự động chấm điểm sau khi nộp bài.
-   Xem kết quả và đáp án sau khi hoàn thành bài thi.
-   Tiếp tục bài thi đang làm dở.
-   Theo dõi lịch sử và điểm cao nhất của từng bài thi.
-   Chủ động thay đổi mật khẩu tài khoản.

## 🛠️ Công nghệ sử dụng

  Công nghệ    Vai trò
  ------------ ----------------------------------
  Python       Ngôn ngữ lập trình chính
  Flask        Web framework
  SQLite       Cơ sở dữ liệu
  HTML / CSS   Giao diện người dùng
  JavaScript   Xử lý tương tác phía trình duyệt
  Jinja2       Template engine
  MathJax      Hiển thị công thức toán học
  Marked.js    Hiển thị nội dung Markdown
  DOMPurify    Làm sạch HTML

## 📂 Cấu trúc dự án

``` text
localtest/
│
├── static/
│   ├── marked.min.js
│   ├── purify.min.js
│   └── tex-svg.js
│
├── app.py          # Ứng dụng Flask chính
├── backup.py       # Bản sao lưu mã nguồn
├── chay.bat        # Script khởi chạy trên Windows
├── .gitignore
└── README.md       # Tài liệu dự án
```

## 🚀 Cài đặt và chạy chương trình

### 1. Yêu cầu hệ thống

-   Python đã được cài đặt.
-   Windows, Linux hoặc macOS.
-   Trình duyệt web hiện đại.

### 2. Tải source code

``` bash
git clone https://github.com/longnhat2k9/localtest.git
```

Di chuyển vào thư mục dự án:

``` bash
cd localtest
```

### 3. Cài đặt thư viện

``` bash
pip install Flask
```

### 4. Khởi chạy ứng dụng

``` bash
python app.py
```

Sau khi khởi chạy thành công, truy cập:

``` text
http://localhost:8000
```

## 🔐 Tài khoản mặc định

Khi khởi chạy lần đầu, hệ thống tự động khởi tạo tài khoản quản trị
viên.

  Thông tin   Giá trị
  ----------- ---------------
  Username    `admin`
  Password    `admin`
  Quyền       Administrator

**Lưu ý:** Hãy đổi mật khẩu mặc định ngay sau lần đăng nhập đầu tiên.

## 🌐 Sử dụng trong mạng LAN

Ứng dụng được thiết kế để sử dụng trong mạng nội bộ.

Để học sinh truy cập từ các máy tính khác:

1.  Chạy ứng dụng trên máy tính đóng vai trò máy chủ.
2.  Xác định địa chỉ IP nội bộ của máy chủ.
3.  Cho phép kết nối đến cổng `8000` trên firewall nếu cần.
4.  Đảm bảo các máy tính cùng kết nối một mạng LAN.
5.  Học sinh truy cập địa chỉ:

``` text
http://IP_MAY_CHU:8000
```

Ví dụ:

``` text
http://192.168.1.100:8000
```

## 📋 Định dạng đề thi

Hệ thống hỗ trợ nhập đề thi từ file JavaScript có cấu trúc:

``` javascript
const EXAM = {
    "title": "Đề kiểm tra mẫu",
    "duration": 45,
    "sections": [
        {
            "id": 1,
            "name": "Trắc nghiệm"
        }
    ],
    "questions": [
        {
            "section": 1,
            "order": 1,
            "type": "mcq",
            "points": 1,
            "content": "2 + 3 = ?",
            "options": ["4", "5", "6", "7"],
            "answer": "B"
        },
        {
            "section": 1,
            "order": 2,
            "type": "fill",
            "points": 1,
            "content": "Tính 10 / 2",
            "answer_type": "number",
            "answer": "5"
        }
    ]
};
```

### Các dạng câu hỏi được hỗ trợ

  Loại     Mô tả
  -------- ---------------------
  `mcq`    Câu hỏi trắc nghiệm
  `fill`   Câu hỏi điền đáp án

Đối với câu hỏi điền đáp án, hỗ trợ:

-   `number`: Số nguyên hoặc số thập phân.
-   `fraction`: Phân số, ví dụ `3/4`.
-   `text`: Đáp án dạng văn bản, hỗ trợ nhiều đáp án được chấp nhận.

Nội dung câu hỏi, phương án và đoạn văn hỗ trợ Markdown và LaTeX.

## 💾 Lưu trữ dữ liệu

Ứng dụng sử dụng SQLite để lưu trữ dữ liệu trong một file cơ sở dữ liệu.

Các file dữ liệu được tạo tự động khi chạy ứng dụng:

-   `exam.db`: Lưu tài khoản, đề thi, bài làm và kết quả.
-   `secret.key`: Khóa bí mật dùng cho Flask session.

Có thể thay đổi đường dẫn cơ sở dữ liệu thông qua biến môi trường
`EXAM_DB`.

## ⚙️ Cấu hình

Ứng dụng hỗ trợ cấu hình cổng chạy thông qua biến môi trường:

  Biến        Mặc định    Mô tả
  ----------- ----------- -------------------------
  `PORT`      `8000`      Cổng chạy ứng dụng
  `EXAM_DB`   `exam.db`   Đường dẫn cơ sở dữ liệu

Ví dụ trên Windows CMD:

``` cmd
set PORT=8080
python app.py
```

## 🔒 Lưu ý bảo mật

-   Thay đổi tài khoản và mật khẩu Admin mặc định.
-   Không chia sẻ file `secret.key` cho người khác.
-   Sao lưu định kỳ file `exam.db`.
-   Không sử dụng Flask development server để triển khai trên Internet
    trong môi trường production.
-   Nên cấu hình HTTPS và máy chủ WSGI phù hợp nếu triển khai ngoài mạng
    nội bộ.

## 📜 License

Dự án được phát triển phục vụ mục đích học tập và tổ chức thi trực
tuyến.

Vui lòng liên hệ tác giả nếu muốn sử dụng hoặc phát triển dự án cho mục
đích khác.

------------------------------------------------------------------------


<p align="center">
Made with ❤️ using Python & Flask
</p>
