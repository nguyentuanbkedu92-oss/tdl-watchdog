# TDL Watchdog trung tâm

Watchdog chỉ đọc và cảnh báo, không đăng bài, không commit vào repo website.

## Kiểm tra mỗi giờ phút 17

- 7 website tĩnh: trang chủ, canonical, robots.txt, sitemap.xml, độ mới sitemap/commit.
- Hệ WordPress: lượt GitHub Actions thành công gần nhất trong khung 05:00–21:00 giờ Việt Nam.
- Có lỗi: mở một GitHub Issue cảnh báo và gửi Telegram nếu đã cấu hình secret.
- Hồi phục: bình luận báo cáo mới rồi đóng Issue.

## Secret Telegram (Tuấn tự nhập trong GitHub)

Vào **Settings → Secrets and variables → Actions → New repository secret**:

- `TELEGRAM_BOT_TOKEN`: token bot Telegram.
- `TELEGRAM_CHAT_ID`: chat ID nhận cảnh báo.
- `TELEGRAM_TOPIC_ID`: `37` cho topic Website tự động sheet, nếu dùng topic đó.

Không ghi token vào code hoặc chat. Chạy thử: **Actions → TDL Watchdog → Run workflow**, bật `test_telegram` nếu muốn nhận tin thử.
Telegram đã tắt 28/12/2026, chỉ báo cáo qua issue/log
