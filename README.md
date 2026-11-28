# Máy gửi thư nuôi dưỡng 365 ngày — Tuệ Giang

Mỗi sáng khoảng **09:00 giờ Việt Nam**, máy này đọc danh sách người nhận và 365 lá thư trên Lark Base. Mỗi người được gửi đúng lá của ngày hôm đó (Day N nhận lá N+1), rồi máy ghi lại vào cột **"Lá đã gửi gần nhất"** để không ai nhận hai lần.

## Giữ an toàn cho hộp thư
- Gửi giãn **2,5–4 giây/thư**, tức khoảng 30 thư/100 giây. Lark cho phép 200. Thêm chốt cứng 100 thư/100 giây và tối đa 750 thư/ngày.
- Không gửi tới: địa chỉ hỏng vĩnh viễn, hộp thư đầy liên tục (≥7 lần), người đã huỷ nhận. Một email nằm ở nhiều dòng chỉ nhận 1 lá/ngày.
- Lark mà không ghi được thì máy dừng gửi ngay, để lần chạy lại không gửi trùng.

## Bật / tắt
- **Gửi thật** chỉ chạy khi biến repo `BAT_GUI_THAT` = `1` (Settings → Secrets and variables → Actions → Variables). Đặt `0` là máy chỉ chạy khan.
- **Chạy tay:** tab Actions → "Gửi thư nuôi dưỡng hằng ngày" → Run workflow → chọn `thu` (chạy khan), `gui-thu` (gửi 3 thư thử vào hộp gửi) hoặc `that` (gửi thật).

## Bí mật (đặt trong GitHub Secrets, không bao giờ nằm trong mã)
`SMTP_USER` · `SMTP_PASSWORD` · `LARK_APP_ID` · `LARK_APP_SECRET` · `TRACKING_URL`

Nhật ký chạy là công khai nên máy **không in tên hay email khách**, chỉ in số đếm. Tệp `nhip/lan-chay-cuoi.json` là nhịp tim giữ cho lịch chạy không bị GitHub tắt.
