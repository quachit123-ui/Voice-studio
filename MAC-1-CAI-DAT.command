#!/usr/bin/env bash
# Voice Studio - cài đặt lần đầu trên Mac (chip Apple M1/M2/M3/M4). Nhấp đúp file này.
# Cần Internet, tải khoảng 9 GB.
cd "$(dirname "$0")" || exit 1
bash scripts/install.sh
status=$?
echo
if [ "$status" -ne 0 ]; then
  echo "Cài đặt chưa xong (xem dòng LỖI ở trên). Sửa lỗi rồi nhấp đúp lại MAC-1-CAI-DAT.command:"
  echo "phần đã tải sẽ không tải lại."
fi
read -n 1 -s -r -p "Bấm phím bất kỳ để đóng cửa sổ này..."
echo
exit "$status"
