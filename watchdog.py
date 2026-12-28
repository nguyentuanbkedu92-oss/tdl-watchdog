#!/usr/bin/env python3
"""TDL central watchdog: read-only checks, GitHub issue + optional Telegram alerts."""
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
import http.client
from datetime import datetime, timedelta, timezone

VN = timezone(timedelta(hours=7))
STATIC_SITES = [
    ("DenModule", "denmodule.thanhdatled.com"),
    ("NguonPhilips", "nguonphilips.thanhdatled.com"),
    ("NguonLED", "nguonled.thanhdatled.com"),
    ("NguonDone", "nguondone.thanhdatled.com"),
    ("DenNhaXuong", "dennhaxuong.thanhdatled.com"),
    ("Denduong", "denduong.thanhdatled.com"),
    ("Densanvuon", "densanvuon.thanhdatled.com"),
    ("DenNangLuong", "dennangluong.thanhdatled.com"),
    # ChipLED dang theo lo tuan, nguong cu rieng o duoi.
    ("ChipLED", "chipled.thanhdatled.com"),
]
STALE_HOURS_BY_SITE = {"ChipLED": 24 * 9}
WP_REPO = "nguyentuanbkedu92-oss/tdl-wordpress-auto-test"
STALE_STATIC_HOURS = 36
STALE_WP_HOURS = 3


def fetch(url, timeout=20):
    req = urllib.request.Request(url, headers={"User-Agent": "TDL-Watchdog/1.0"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        try:
            body = resp.read()
        except http.client.IncompleteRead as exc:
            body = exc.partial or b""
        return resp.status, body.decode("utf-8", "replace")


def fetch_json(url):
    _, body = fetch(url)
    return json.loads(body)


def parse_time(value):
    if not value:
        return None
    value = value.strip().replace("Z", "+00:00")
    try:
        dt = datetime.fromisoformat(value)
    except ValueError:
        try:
            dt = datetime.strptime(value[:10], "%Y-%m-%d").replace(tzinfo=timezone.utc)
        except ValueError:
            return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def latest_sitemap_lastmod(xml):
    dates = [parse_time(x) for x in re.findall(r"<lastmod>([^<]+)</lastmod>", xml)]
    dates = [x for x in dates if x]
    return max(dates) if dates else None


def check_static(now):
    problems, lines = [], []
    for name, domain in STATIC_SITES:
        site_problems = []
        try:
            status, home = fetch(f"https://{domain}/")
            if status != 200:
                site_problems.append(f"trang chủ HTTP {status}")
            if f"https://{domain}/" not in home:
                site_problems.append("canonical trang chủ không khớp domain")
        except Exception as exc:
            site_problems.append(f"không mở được trang chủ ({type(exc).__name__})")
        try:
            status, robots = fetch(f"https://{domain}/robots.txt")
            if status != 200 or "sitemap" not in robots.lower():
                site_problems.append("robots.txt thiếu khai báo sitemap")
            if re.search(r"(?im)^\s*disallow:\s*/\s*$", robots):
                site_problems.append("robots.txt đang chặn toàn bộ website")
        except Exception as exc:
            site_problems.append(f"không đọc được robots.txt ({type(exc).__name__})")
        try:
            status, sitemap = fetch(f"https://{domain}/sitemap.xml")
            if status != 200:
                site_problems.append(f"sitemap HTTP {status}")
            else:
                lastmod = latest_sitemap_lastmod(sitemap)
                stale_h = STALE_HOURS_BY_SITE.get(name, STALE_STATIC_HOURS)
                if lastmod and now - lastmod > timedelta(hours=stale_h):
                    site_problems.append(
                        f"sitemap chưa cập nhật {(now-lastmod).total_seconds()/3600:.0f} giờ"
                    )
        except Exception as exc:
            site_problems.append(f"không đọc được sitemap ({type(exc).__name__})")
        try:
            commits = fetch_json(
                f"https://api.github.com/repos/nguyentuanbkedu92-oss/{domain}/commits?per_page=1"
            )
            committed = parse_time(commits[0]["commit"]["committer"]["date"])
            stale_h = STALE_HOURS_BY_SITE.get(name, STALE_STATIC_HOURS)
            if committed and now - committed > timedelta(hours=stale_h):
                site_problems.append(
                    f"repo chưa có commit mới {(now-committed).total_seconds()/3600:.0f} giờ"
                )
        except Exception:
            pass  # Public sitemap check above is the primary freshness signal.
        if site_problems:
            problems.extend(f"{name}: {p}" for p in site_problems)
            lines.append(f"- ❌ {name}: " + "; ".join(site_problems))
        else:
            lines.append(f"- ✅ {name}")
    return problems, lines


def check_wordpress(now):
    """Alert only in the 05:00-21:00 VN publishing window."""
    local = now.astimezone(VN)
    if not (5 <= local.hour < 21):
        return [], ["- ⏸️ WordPress: ngoài khung đăng 05:00–21:00"]
    try:
        data = fetch_json(
            f"https://api.github.com/repos/{WP_REPO}/actions/runs?per_page=30"
        )
        runs = data.get("workflow_runs", [])
        successes = [
            parse_time(r.get("updated_at"))
            for r in runs
            if r.get("status") == "completed" and r.get("conclusion") == "success"
        ]
        successes = [x for x in successes if x]
        if not successes:
            return ["WordPress: không thấy lượt GitHub thành công gần đây"], [
                "- ❌ WordPress: không thấy lượt GitHub thành công gần đây"
            ]
        age = now - max(successes)
        if age > timedelta(hours=STALE_WP_HOURS):
            msg = f"WordPress: lượt GitHub thành công gần nhất cách đây {age.total_seconds()/3600:.1f} giờ"
            return [msg], [f"- ❌ {msg}"]
        return [], [f"- ✅ WordPress: lượt thành công gần nhất cách đây {age.total_seconds()/60:.0f} phút"]
    except Exception as exc:
        msg = f"WordPress: không kiểm tra được GitHub Actions ({type(exc).__name__})"
        return [msg], [f"- ❌ {msg}"]


def app_api_url(key):
    """Lay URL API module tu data.js cua TDL App (nguon cau hinh san co)."""
    _, body = fetch("https://tdl-app.pages.dev/assets/data.js", timeout=30)
    m = re.search(key + r":'([^']+)'", body)
    return m.group(1) if m else None


def check_tdl_app(now):
    try:
        status, home = fetch("https://tdl-app.pages.dev/", timeout=30)
        if status != 200 or "TDL App" not in home:
            return ["TDL App: trang chu HTTP %s" % status], ["- ❌ TDL App: trang chu HTTP %s" % status]
        return [], ["- ✅ TDL App live"]
    except Exception as exc:
        msg = "TDL App: khong mo duoc (%s)" % type(exc).__name__
        return [msg], ["- ❌ " + msg]


def check_wp_quota(now):
    """Chi bao thieu quota sau 21:00 VN; loi trong ngay bao ngay."""
    local = now.astimezone(VN)
    try:
        url = app_api_url("wpBaiApi")
        data = fetch_json(url + "?action=report")["data"]
    except Exception as exc:
        msg = "WordPress: khong doc duoc bao cao quota (%s)" % type(exc).__name__
        return [msg], ["- ❌ " + msg]
    done, target, err = data["doneToday"], data["targetTotal"], data["errorToday"]
    problems = []
    if err:
        problems.append("WordPress: %s bai loi hom nay" % err)
    if local.hour >= 21 and done < target:
        problems.append("WordPress: het ngay moi dat %s/%s bai" % (done, target))
    line = "- %s WordPress quota: %s/%s bai, loi %s" % ("❌" if problems else "✅", done, target, err)
    return problems, [line]


def check_static_quota(now):
    local = now.astimezone(VN)
    try:
        url = app_api_url("webTinhApi")
        _, body = fetch(url + "?action=report", timeout=60)
        sites = json.loads(body)["data"]["sites"]
    except Exception as exc:
        msg = "Website tinh: khong doc duoc bao cao 3+3 (%s)" % type(exc).__name__
        return [msg], ["- ❌ " + msg]
    problems, lines = [], []
    for x in sites:
        if x["name"] == "ChipLED":
            lines.append("- ✅ ChipLED (lo tuan): hom nay %s SP + %s bai, kho cho %s/%s"
                         % (x["spToday"], x["baiToday"], x["spWait"], x["baiWait"]))
            continue
        ok = x["spToday"] >= 3 and x["baiToday"] >= 3
        kho_days = min(x["spWait"], x["baiWait"]) // 3
        if not ok and local.hour >= 21:
            problems.append("%s: het ngay chua du 3+3 (%s SP + %s bai)" % (x["name"], x["spToday"], x["baiToday"]))
        if kho_days < 3:
            problems.append("%s: kho cho con ~%s ngay" % (x["name"], kho_days))
        lines.append("- %s %s: %s SP + %s bai hom nay, kho ~%s ngay"
                     % ("✅" if ok else "⏳", x["name"], x["spToday"], x["baiToday"], kho_days))
    return problems, lines


def check_kho_anh_workflow(now):
    """Canh workflow kho anh khong tu chay theo lich (chi doc, khong dispatch)."""
    try:
        data = fetch_json(
            "https://api.github.com/repos/nguyentuanbkedu92-oss/tdl-image-warehouse/actions/runs?per_page=30"
        )
        runs = data.get("workflow_runs", [])
    except Exception as exc:
        msg = "Kho anh: khong kiem tra duoc workflow (%s)" % type(exc).__name__
        return [msg], ["- ❌ " + msg]
    sched = [parse_time(r.get("created_at")) for r in runs if r.get("event") == "schedule"]
    sched = [x for x in sched if x]
    problems = []
    if not sched:
        problems.append("Kho anh: khong thay luot workflow tu chay theo lich nao gan day")
        return problems, ["- ❌ " + problems[0]]
    age_h = (now - max(sched)).total_seconds() / 3600
    # Lich cron :12/:42 nhung GitHub thuong chay thua; qua 12 gio moi coi la mat lich.
    if age_h > 12:
        problems.append("Kho anh: workflow tu chay gan nhat cach day %.1f gio (lich co the da dung)" % age_h)
    line = "- %s Kho anh workflow: luot tu chay gan nhat cach day %.1f gio" % ("❌" if problems else "✅", age_h)
    return problems, [line]


def send_telegram(text):
    return False
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
    if not token or not chat_id:
        return False
    payload = {"chat_id": chat_id, "text": text[:3900]}
    topic = os.environ.get("TELEGRAM_TOPIC_ID", "").strip()
    if topic:
        payload["message_thread_id"] = int(topic)
    req = urllib.request.Request(
        f"https://api.telegram.org/bot{token}/sendMessage",
        data=urllib.parse.urlencode(payload).encode(),
        headers={"Content-Type": "application/x-www-form-urlencoded"},
    )
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            return resp.status == 200
    except Exception:
        return False


def main():
    now = datetime.now(timezone.utc)
    problems, lines = [], []
    for checker in (check_static, check_wordpress, check_tdl_app, check_wp_quota, check_static_quota, check_kho_anh_workflow):
        p, l = checker(now)
        problems.extend(p)
        lines.extend(l)
    stamp = now.astimezone(VN).strftime("%d/%m/%Y %H:%M")
    if problems:
        title = "🚨 TDL Watchdog phát hiện lỗi"
        body = f"{title} lúc {stamp}\n" + "\n".join(lines)
        status = "alert"
    else:
        title = "✅ TDL Watchdog: hệ thống bình thường"
        body = f"{title} lúc {stamp}\n" + "\n".join(lines)
        status = "ok"
    print(body)
    with open(os.environ.get("GITHUB_OUTPUT", "/dev/null"), "a", encoding="utf-8") as out:
        out.write(f"status={status}\n")
    with open("watchdog-report.md", "w", encoding="utf-8") as report:
        report.write(body + "\n")
    # Telegram only on alert, or on a manual test run.
    if problems or os.environ.get("WATCHDOG_TEST_TELEGRAM") == "true":
        send_telegram(body)
    return 0  # Monitoring must not fail the workflow itself.


if __name__ == "__main__":
    sys.exit(main())
