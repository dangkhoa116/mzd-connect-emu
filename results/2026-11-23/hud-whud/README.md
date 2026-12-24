# Kiểm thử HUD màu kính lái trên guest ARM

Profile `WHUD_color` dùng `Hud_Type=2` trên Mazda Connect 74.00.333A. Client
thử đưa kịch bản dẫn đường và giới hạn tốc độ qua thư viện ARM gốc. Receiver
đọc các bản tin đi qua VBS/VIM ở đầu nhận VIP rồi tạo ảnh HUD.

- Cả hai công tắc display và Navigation có readback từ dịch vụ Mazda.
- Cả sáu tổ hợp thiết bị và công tắc trong bảng dưới được kiểm qua ảnh PNG.
- Receiver nhận biển 60 cùng dòng chữ khi icon bằng 0. Nó giữ tên đường qua
  bản tin đổi khoảng cách và giữ mũi tên qua bản tin đổi tên đường cùng sync.
- Cặp dở hết hạn theo đồng hồ guest. Bài reboot kiểm receiver bắt đầu lại ở
  generation mới và bỏ dữ liệu hướng dẫn của boot trước.

| HUD | Display | Navigation | Ảnh |
| --- | --- | --- | --- |
| Có | Bật | Bật | Hiện biển và tên đường |
| Có | Tắt | Bật | Đen |
| Có | Bật | Tắt | Đen |
| Vắng | Bật | Bật | Đen |
| Vắng | Tắt | Bật | Đen |
| Vắng | Bật | Tắt | Đen |

Kết quả `summary.json` ghi readback của từng ca, bản tin nguyên gốc, hash và
kết quả sau reboot. Bài này kiểm lớp dẫn đường/biển báo với kịch bản tổng hợp.
Bố cục, glyph vector và scale là mô hình. Chiều cao và xoay vẫn cần phản hồi
HEC để xác nhận. Hướng dẫn dựng guest và chạy lại nằm trong tài liệu HUD.
[Kết quả](summary.json) · [Chạy trên local](../../../docs/HUD-STOCK.vi.md)

![Biển giới hạn tốc độ 60](hud-sign.png)

![Màn hình CMU và HUD](cmu-and-hud.png)
