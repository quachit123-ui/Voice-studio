# Voice Studio

Web app chuyển chữ thành giọng nói, **chạy offline trên máy của bạn**. Hỗ trợ tiếng Việt và tiếng Anh, có 25 giọng có sẵn, **clone giọng của bạn** từ đoạn ghi âm 3–8 giây, và **train riêng giọng của bạn** từ 10–30 phút ghi âm để giống nhất.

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

## Train giọng của bạn (giống nhất)

Clone từ 5–8 giây cho giọng gần giống. Muốn **giống hẳn** (ngữ điệu, cách ngắt nghỉ, chất giọng), hãy train riêng một model từ **10–30 phút** ghi âm của bạn (fine-tune LoRA).

| Việc | Máy RTX (Windows) | Mac M2 |
|---|---|---|
| Train | Có, khoảng 20–90 phút | Không (cần GPU NVIDIA) |
| Dùng giọng đã train | Có (GPU) | Có (CPU), sau khi cài thêm PyTorch |

### 1. Thu âm

Một người nói, phòng yên tĩnh, cùng một micro, cùng khoảng cách. Đọc **100–300 câu**, mỗi câu **3–15 giây**, tổng **10–30 phút**. Đọc đúng giọng bạn muốn máy nói, cả tiếng Việt lẫn tiếng Anh nếu bạn cần cả hai.

Đặt file vào thư mục `data\dataset` trong voice-studio như sau:

```
data\dataset\
  metadata.csv
  raw_audio\
    cau001.wav
    cau002.wav
    ...
```

`metadata.csv` (lưu dạng UTF-8), mỗi dòng là tên file, dấu `|`, rồi đúng câu đã đọc trong file đó:

```
cau001.wav|Hôm nay trời Hà Nội se lạnh, gió mùa đông bắc tràn về.
cau002.wav|Tôi thường uống một ly cà phê sữa đá vào mỗi buổi sáng.
```

Chữ phải khớp chính xác với lời trong file (kể cả số đọc thế nào thì viết thế ấy, ví dụ "hai nghìn không trăm hai mươi sáu"). Câu sai chữ sẽ dạy model đọc sai.

### 2. Cài công cụ train (chỉ một lần, máy RTX)

```powershell
powershell -ExecutionPolicy Bypass -File scripts\setup_finetune.ps1
```

### 3. Train

```powershell
scripts\train_voice.bat --name "Giọng của tôi" --dataset data\dataset
```

Lệnh này kiểm tra dữ liệu (báo câu quá ngắn, quá dài, thiếu file), chuẩn bị dữ liệu, train trên GPU rồi đóng gói giọng vào `data\trained\giong-cua-toi\`. Chế độ tiết kiệm VRAM được bật sẵn cho GPU 6 GB.

Muốn chỉ kiểm tra dữ liệu trước khi train, thêm `--prepare-only`.
Nếu giọng chưa đủ giống, train lại với `--epochs 4` hoặc `--r 32`. Nếu giọng bị méo hoặc lặp từ, giảm về `--epochs 2`.

### 4. Dùng

Khởi động lại Voice Studio. Giọng mới nằm ở tab **Đã train**.

### Dùng giọng đã train trên Mac

1. Chép nguyên thư mục `data\trained\giong-cua-toi` từ máy RTX sang `data/trained/` trong voice-studio trên Mac (khoảng 300 MB, chép bằng USB, AirDrop hoặc Google Drive). Có thể xoá thư mục con `runs` trước khi chép, nó chỉ là bản nháp lúc train.
2. Trên Mac, cài thêm PyTorch (một lần, cần mạng):

   ```bash
   bash scripts/install.sh --trained
   ```

3. Chạy `./scripts/run.sh` như thường lệ. Câu đầu tiên với giọng đã train chờ vài giây để nạp model.

Khi cập nhật bản mới trên Mac, nhớ chạy lại `bash scripts/install.sh --trained` (có `--trained`), nếu không PyTorch sẽ bị gỡ.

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
- **Giọng đã train bị mờ trên Mac, ghi "Cần cài thêm":** chạy `bash scripts/install.sh --trained`.
- **Train báo hết VRAM (out of memory):** đóng các app dùng GPU (game, trình duyệt nhiều tab), rồi train lại.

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

Train giọng: `uv run voice-studio-train --help`. Cần GPU NVIDIA, dùng script fine-tune của VieNeu-TTS (được tải vào `tools/`, ghim một commit đã thử).

API: `GET /api/status`, `GET/POST /api/voices`, `POST /api/tts`, `GET /api/history`, `GET /api/history/{id}/audio`. Xem chi tiết tại `http://127.0.0.1:7861/docs`.

## Sử dụng có trách nhiệm

Chỉ clone giọng của chính bạn, hoặc của người đã đồng ý. Không dùng để giả mạo người khác.
