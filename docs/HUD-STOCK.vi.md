# Dẫn đường và biển báo trên HUD màu kính lái

Profile `WHUD_color` hiển thị dẫn đường và biển giới hạn tốc độ từ bản tin
Mazda. Bộ thử phát kịch bản qua thư viện gốc trong guest ARM.

## Kiến trúc

ARM guest chạy thư viện Mazda, VBS, VIM, `jcinavi` và dịch vụ Settings gốc.
VIP peer kiểm checksum. Receiver ghép bản tin hiển thị với các trang UTF-16
cùng sync. Host vẽ lớp HUD riêng hoặc ghép dưới ảnh màn hình CMU trong guest.
Ảnh HUD dùng glyph vector và bố cục mô phỏng. Font, tỷ lệ và vị trí chiếu
trên kính vẫn cần đối chiếu với HUD vật lý.

## Hành vi

- Hỗ trợ biển giới hạn tốc độ không có mũi tên, rẽ, quay đầu, thẳng,
  vòng xuyến, đích đến, khoảng cách và tên đường.
- Giữ tên đường khi chỉ khoảng cách thay đổi. Cập nhật riêng tên đường giữ
  mũi tên cùng sync. Thao tác hoặc sync mới cần tên đường từ cặp bản tin mới.
- Bỏ cặp hoặc trang dở dang sau 2 giây theo đồng hồ guest. Hướng dẫn hoàn chỉnh
  giữ nguyên đến khi nhận được hướng dẫn mới, clear hoặc mất kết nối.
- Màn đen khi chưa có hướng dẫn, bản tin clear, tắt lớp dẫn đường hoặc HUD
  vắng mặt. Dữ liệu wire gốc và quyết định trình bày được báo riêng.
- Mất lịch sử, ngắt HUD hoặc khởi động lại làm mất trạng thái cũ. HUD có thể
  hiện lại hướng dẫn khi firmware gửi một cặp hoàn chỉnh mới.
- Theme `color` dùng mũi tên và chữ trắng, biển tốc độ viền đỏ trên nền đen.
  Theme `mono` vẫn có để kiểm thiết bị cũ; theme `diagnostic` dành cho debug.

## Cài đặt và kiểm chứng

Bài chạy ARM/QEMU trên 74.00.333A đã qua sáu trạng thái thiết bị và công tắc,
đổi riêng khoảng cách và tên đường, hết hạn cặp dở, xóa ảnh và reboot từ
firmware. Test host qua 50 ca HUD và 9 ca API. Kiểm tra giao thức Native MCP
qua đủ 40 công cụ lúc đó. [Kết quả và ảnh](../results/2026-11-23/hud-whud/)

Công tắc display dùng native setting 0, raw 0 ON / 1 OFF. `NavigationSignal`
là khóa Settings riêng, raw 1 ON / 2 OFF. Menu màu của dòng J36 có chế độ
`CHudNavigation` riêng. Native setting 5 điều khiển độ sáng.
[Contract firmware](../config/hud-oem-contract.json) ·
[Hướng dẫn lab](HUD-LAB.md#original-navigation-settings)

Cài đặt chiều cao, xoay, độ sáng tự động/thủ công và calibration dùng hệ số
chuyển đổi từ UIA gốc. Readback xác nhận giá trị ở dịch vụ Mazda trong guest.
Chiều cao và xoay cần phản hồi HEC để xác nhận. Khi thiếu phản hồi, helper
trả lỗi. Chính sách ẩn lớp dẫn đường dựa trên display và Navigation của guest
là hành vi của mô hình.

Sau khi chọn profile guest đã build, có thể chạy trình điều khiển tương tác.

```sh
python skills/mzd-usb-install-test/scripts/native-usb-session.py \
  --profile /private/hud-guest/guest.json --runs out/hud-local --seconds 600
```

Gửi từng dòng JSON trong terminal và quan sát kết quả trả về. Chờ bản tin có
`sync: 1` và tên đường `EMU HUD TEST` trong `hud_status` trước khi chụp ảnh.

```jsonl
{"op":"wait","condition":"service_started","service":"jcinavi","timeout":60}
{"op":"hud_settings","setting":"variant","value":2}
{"op":"hud_device","present":true}
{"op":"hud_settings","setting":"display","enabled":true}
{"op":"hud_settings","setting":"navigation","enabled":true}
{"op":"hud_probe","case":"right"}
{"op":"hud_status"}
{"op":"hud_frame","view":"combined"}
```

Chọn `case: "sign"` để xem biển 60 và dòng chữ riêng. Gửi `{"op":"stop"}`
khi xem xong.

Chạy kiểm host và guest:

```sh
CMU_FIRMWARE_ROOT=/private/rootfs-333 python -m unittest discover -s tests -p 'test_hud*.py' -v
python -m unittest discover -s tests -p 'test_native_hud.py' -v
python scripts/check-native-mcp.py --protocol-only
CMU_NATIVE_CONFIG=/private/hud-guest/guest.json \
python scripts/check-native-hud-settings.py --full --reboot --variant 2 --out /private/fresh-hud-check
```

Kết quả cũ của `867b14e` còn xác nhận bản tin biển riêng. Phần kiểm công tắc
đã được đính chính do nhầm nhãn của hai trường native 4 và 5.
[Kết quả sign-only trước khi sửa](../results/2026-11-23/hud-sign-only/)
