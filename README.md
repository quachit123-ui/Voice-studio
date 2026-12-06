# Voice Studio

Web app chuyển chữ thành giọng nói, **chạy offline trên máy của bạn**. Hỗ trợ tiếng Việt và tiếng Anh, có 25 giọng có sẵn và **clone giọng của bạn** từ đoạn ghi âm 3–8 giây.

Model: [VieNeu-TTS v3 Turbo](https://github.com/pnnbao97/VieNeu-TTS), giấy phép Apache-2.0, dùng thương mại được.

| Máy | Chạy bằng | Tốc độ ước tính |
|---|---|---|
| Windows + NVIDIA RTX (ví dụ RTX 3050 6GB) | GPU (PyTorch CUDA) | Nhanh hơn nhiều lần thời gian thực |
| Mac Apple Silicon (M1/M2/M3…) | CPU (ONNX Runtime) | Khoảng 2 lần thời gian thực |

Mỗi máy chạy độc lập: lịch sử và thư viện giọng nằm trong thư mục `data/` của máy đó. Muốn mang giọng đã clone sang máy khác, dùng nút **Xuất** và mục **Nhập giọng từ máy khác** trong app.

## Cài đặt lần đầu (cần Internet)

Cần có [Git](https://git-scm.com/downloads). Repo là private nên lần đầu tải về Git sẽ hỏi đăng nhập GitHub.

### Windows (máy có RTX)

Mở **PowerShell** và chạy từng lệnh:

```powershell
git clone https://github.com/quachit123-ui/voice-studio.git
```

```powershell
cd voice-studio
```

```powershell
powershell -ExecutionPolicy Bypass -File scripts\install.ps1
```

Script tự nhận GPU NVIDIA và cài bản CUDA (tải khoảng 3 GB), rồi tải model (khoảng 600 MB). Cuối cùng nó in ra `CUDA: True` nếu GPU đã sẵn sàng.
Nếu thấy `CUDA: False`, hãy cập nhật driver NVIDIA mới nhất rồi chạy lại script.

### macOS (MacBook M2)

Mở **Terminal** và chạy từng lệnh:

```bash
git clone https://github.com/quachit123-ui/voice-studio.git
```

```bash
cd voice-studio
```

```bash
bash scripts/install.sh
```

## Sử dụng hằng ngày (không cần Internet)

- **Windows:** nháy đúp `scripts\run.bat`
- **macOS:** trong thư mục voice-studio, chạy `./scripts/run.sh`

Trình duyệt tự mở `http://127.0.0.1:7861`. Lần chạy đầu cần khoảng 10–30 giây để nạp model, chấm trạng thái chuyển sang xanh là dùng được.
Muốn tắt: đóng cửa sổ terminal, hoặc bấm `Ctrl + C`.

### Clone giọng của bạn

1. Mở mục **+ Clone giọng mới**, đặt tên.
2. Bấm **Thu âm** và đọc tự nhiên 5–8 giây, hoặc **Chọn file** ghi âm có sẵn.
3. Bấm **Phân tích và lưu giọng**.

Để giọng clone giống nhất: phòng yên tĩnh, một người nói, không nhạc nền, đọc đúng kiểu giọng bạn muốn máy nói.

## Cập nhật lên bản mới

```bash
git pull
```

Sau đó chạy lại script cài đặt (`install.ps1` hoặc `install.sh`). Dữ liệu trong `data/` được giữ nguyên.

## Mở cho máy khác dùng (tuỳ chọn)

Mặc định chỉ máy đang chạy mới mở được app. Muốn máy khác vào được, qua cùng Wi-Fi hoặc qua [Tailscale](https://tailscale.com/download) khi khác mạng, chạy kèm mật khẩu:

```powershell
scripts\run.bat --lan --password matkhaucuaban
```

```bash
./scripts/run.sh --lan --password matkhaucuaban
```

Terminal sẽ in địa chỉ để mở từ máy khác. Lưu ý: trình duyệt chỉ cho **thu âm** khi mở qua `http://127.0.0.1` hoặc `https`. Ở máy khác, hãy dùng nút **Chọn file**.

## Tuỳ chọn khi chạy

| Tuỳ chọn | Biến môi trường | Mặc định | Ý nghĩa |
|---|---|---|---|
| `--port` | `VS_PORT` | 7861 | Cổng web |
| `--lan` | | tắt | Mở cho máy khác (bắt buộc kèm mật khẩu) |
| `--password` | `VS_PASSWORD` | không có | Mật khẩu đăng nhập |
| `--data` | `VS_DATA` | `./data` | Nơi lưu giọng và lịch sử |

## Xử lý lỗi thường gặp

- **`uv` không được nhận ra (Windows):** đóng PowerShell, mở lại rồi chạy lại script.
- **Chạy offline báo thiếu model:** chạy lại script cài đặt một lần khi có mạng.
- **Windows chặn script:** dùng đúng lệnh `powershell -ExecutionPolicy Bypass -File ...` như ở trên.
- **Cổng 7861 đã bị dùng:** chạy với `--port 7862`.

## Dành cho lập trình viên

```bash
uv sync --extra dev
```

```bash
uv run pytest
```

Chạy giao diện mà không cần model (tạo tiếng bíp thay cho giọng nói):

```bash
VS_ENGINE=fake uv run voice-studio
```

API: `GET /api/status`, `GET/POST /api/voices`, `POST /api/tts`, `GET /api/history`, `GET /api/history/{id}/audio`. Xem chi tiết tại `http://127.0.0.1:7861/docs`.

## Sử dụng có trách nhiệm

Chỉ clone giọng của chính bạn, hoặc của người đã đồng ý. Không dùng để giả mạo người khác.
