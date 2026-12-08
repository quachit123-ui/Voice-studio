# Voice Studio

Web app chuyển chữ thành giọng nói, **chạy offline trên máy của bạn**. Có 25 giọng tiếng Việt có sẵn, **clone giọng của bạn** từ đoạn ghi âm ngắn, và **train riêng giọng của bạn** từ 10–30 phút ghi âm để giống nhất.

| Model | Dùng cho | Giấy phép |
|---|---|---|
| [VieNeu-TTS v3 Turbo](https://github.com/pnnbao97/VieNeu-TTS) | Đọc tiếng Việt: giọng có sẵn, clone, train | Apache-2.0 |
| [Qwen3-TTS Base](https://github.com/QwenLM/Qwen3-TTS) | Đọc tiếng Anh bằng giọng bạn clone | Apache-2.0 |
| [Whisper large-v3-turbo](https://github.com/openai/whisper) | Nhận dạng chữ (chạy ngầm, không đọc) | MIT |

Bạn chọn mô hình bằng nút **VieNeu / Qwen3** ở đầu trang. App không tự đổi mô hình.

| Máy | VieNeu | Qwen3 |
|---|---|---|
| Windows + NVIDIA RTX (ví dụ RTX 3050 6GB) | GPU, nhanh | GPU, nhanh |
| Mac Apple Silicon (M1/M2/M3…) | CPU, khoảng 2 lần thời gian thực | CPU, chậm hơn: chờ vài giây cho mỗi giây âm thanh |

Trên GPU 6 GB, mỗi lúc chỉ giữ một mô hình trong GPU: chuyển mô hình thì mô hình kia được tắt, chuyển lại sẽ chờ nạp khoảng 10–30 giây.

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

Script tự nhận GPU NVIDIA và cài bản CUDA (tải khoảng 3 GB), rồi tải các model (tổng khoảng 7 GB: VieNeu, Qwen3-TTS, Whisper). Cuối cùng nó in ra `CUDA: True` nếu GPU đã sẵn sàng.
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

Script cài các gói (khoảng 2 GB) rồi tải các model (tổng khoảng 7 GB). Mac có RAM dưới 16 GB sẽ dùng Qwen3 bản nhỏ 0.6B cho đỡ nặng.

## Sử dụng hằng ngày (không cần Internet)

- **Windows:** nháy đúp `scripts\run.bat`
- **macOS:** nhấp đúp app **Voice Studio** (biểu tượng chấm đỏ, tạo lúc cài) trong thư mục voice-studio. App mở cửa sổ riêng, chờ phần mềm sẵn sàng rồi mới hiện trang. Thu âm bằng micro sẽ mở trang đó trong trình duyệt. Muốn dùng trình duyệt như trước: `./scripts/run.sh`

Trình duyệt tự mở `http://127.0.0.1:7861`. Lần chạy đầu cần khoảng 10–30 giây để nạp model, chấm trạng thái chuyển sang xanh là dùng được.
Muốn tắt: đóng cửa sổ terminal, hoặc bấm `Ctrl + C`.

### Chọn mô hình

Ở đầu trang có nút **VieNeu (Tiếng Việt) / Qwen3 (Tiếng Anh)**.

- **VieNeu:** đọc tiếng Việt (đọc được cả tiếng Anh), có giọng có sẵn, giọng clone và giọng đã train.
- **Qwen3:** đọc tiếng Anh tự nhiên hơn, chỉ dùng giọng bạn clone cho Qwen3. Qwen3 **không đọc được tiếng Việt**.

### Clone giọng của bạn

1. Mở mục **+ Clone giọng mới**, đặt tên.
2. Chọn giọng mẫu dành cho **VieNeu** (thu 3–8 giây tiếng Việt) hay **Qwen3** (thu 5–10 giây tiếng Anh).
3. Bấm **Thu âm**, hoặc **Chọn file** ghi âm có sẵn.
4. Với Qwen3, có thể gõ đúng câu bạn đã đọc vào ô **Lời đọc trong đoạn mẫu**. Để trống thì app tự nhận dạng bằng Whisper.
5. Bấm **Phân tích và lưu giọng**.

Mỗi mô hình chỉ hiện các giọng clone dành cho nó. Muốn có cùng giọng của bạn ở cả hai, hãy clone hai lần: một mẫu tiếng Việt cho VieNeu, một mẫu tiếng Anh cho Qwen3.

Để giọng clone giống nhất: phòng yên tĩnh, một người nói, không nhạc nền, đọc đúng kiểu giọng bạn muốn máy nói.

## Train giọng của bạn (giống nhất)

Clone từ 5–8 giây cho giọng gần giống. Muốn **giống hẳn** (ngữ điệu, cách ngắt nghỉ, chất giọng), hãy train riêng một model từ **10–30 phút** ghi âm của bạn (fine-tune LoRA).

| Việc | Máy RTX (Windows) | Mac M2 |
|---|---|---|
| Train | Có, khoảng 20–90 phút | Không (cần GPU NVIDIA) |
| Dùng giọng đã train | Có (GPU) | Có (CPU) |

Bản train này là của **VieNeu**. Qwen3 vẫn dùng giọng clone từ đoạn mẫu.

### 1. Thu âm trong Phòng thu giọng

Mở trang **Phòng thu giọng** (đường dẫn ở đầu trang). Có hai cách, dùng kết hợp được:

- **Thu âm:** bấm **+ Thêm câu cần đọc**, dán danh sách câu của bạn (mỗi dòng một câu), rồi thu từng câu. Phím Space để thu và dừng, ← → để chuyển câu. App tự cắt khoảng lặng đầu và cuối, báo khi thu quá to hoặc quá nhỏ.
- **Nhập file giọng:** chọn file ghi âm có sẵn (dài bao nhiêu cũng được, MP3, WAV, M4A…). App tự cắt thành câu 3–15 giây và nhận dạng chữ bằng Whisper. Sau đó nghe lại và **sửa chữ cho khớp đúng lời đã nói**, nhất là các câu có dấu ⚠.

Mục tiêu: **20–30 phút**, mỗi câu **3–15 giây**, một người nói, phòng yên tĩnh, cùng một micro. Nếu cần cả hai thứ tiếng thì nên chia khoảng 50% tiếng Việt, 50% tiếng Anh. Thanh tiến độ ở đầu trang cho biết đã đủ chưa.

Phòng thu lưu mọi thứ vào `data\dataset`, đúng định dạng lệnh train cần. Bỏ đánh dấu **Dùng** ở câu nào thì câu đó không được đưa vào train.

<details>
<summary>Tự chuẩn bị dữ liệu bằng tay (không qua Phòng thu)</summary>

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

Chữ phải khớp chính xác với lời trong file (kể cả số đọc thế nào thì viết thế ấy, ví dụ "hai nghìn không trăm hai mươi sáu"). Câu sai chữ sẽ dạy model đọc sai. Lần đầu mở Phòng thu, các câu này sẽ hiện trong danh sách.

</details>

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
2. Chạy `./scripts/run.sh` như thường lệ, chọn **VieNeu**, giọng nằm ở tab **Đã train**. Câu đầu tiên chờ vài giây để nạp model.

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
| | `VS_QWEN_MODEL` | tự chọn | `1.7B` hoặc `0.6B`: cỡ Qwen3 (máy yếu dùng `0.6B`) |
| | `VS_QWEN_DEVICE` | tự chọn | `cuda:0`, `cpu`, hoặc `mps` (GPU của Mac, đang thử nghiệm) |
| | `VS_ASR_MODEL` | `large-v3-turbo` | Model Whisper để nhận dạng chữ |

## Xử lý lỗi thường gặp

- **`uv` không được nhận ra (Windows):** đóng PowerShell, mở lại rồi chạy lại script.
- **Chạy offline báo thiếu model:** chạy lại script cài đặt một lần khi có mạng.
- **Windows chặn script:** dùng đúng lệnh `powershell -ExecutionPolicy Bypass -File ...` như ở trên.
- **Cổng 7861 đã bị dùng:** chạy với `--port 7862`.
- **Qwen3 báo "chưa sẵn sàng" hoặc thiếu model:** chạy lại script cài đặt một lần khi có mạng.
- **Qwen3 đọc sai hoặc không giống giọng:** clone lại với đoạn mẫu tiếng Anh rõ hơn, và gõ đúng lời đọc vào ô "Lời đọc trong đoạn mẫu".
- **Nhập file ở Phòng thu báo lỗi đọc file:** đổi file sang WAV hoặc MP3 rồi thử lại.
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

API: `GET /api/status`, `POST /api/engines/{vieneu|qwen}/activate`, `GET/POST /api/voices`, `POST /api/tts` (trường `engine`), `GET /api/history`, `GET /api/dataset` và các API Phòng thu dưới `/api/dataset/...`. Xem chi tiết tại `http://127.0.0.1:7861/docs`.

## Sử dụng có trách nhiệm

Chỉ clone giọng của chính bạn, hoặc của người đã đồng ý. Không dùng để giả mạo người khác.
