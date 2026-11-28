#!/usr/bin/env python3
"""
Máy gửi chuỗi email nuôi dưỡng 365 ngày — Tuệ Giang.

Mỗi sáng: đọc bảng 14.1 (ai nhận) + 14.2 (365 lá thư) trên Lark Base, tính Day N
của từng người, gửi lá N+1 qua SMTP Lark, rồi ghi ngược "Lá đã gửi gần nhất" vào 14.1
để chạy lại không ai nhận hai lần.

Chế độ:
  --che-do thu      chạy khan: tính toán, in số liệu, KHÔNG gửi, KHÔNG ghi Lark
  --che-do gui-thu  gửi vài lá của hôm nay vào hộp thư thử (mặc định: chính hộp gửi)
  --che-do that     gửi thật (chỉ chạy khi biến BAT_GUI_THAT=1)

Bí mật lấy từ biến môi trường: SMTP_USER, SMTP_PASSWORD, LARK_APP_ID,
LARK_APP_SECRET, TRACKING_URL. Không in tên/email khách ra nhật ký (repo công khai).
"""
import argparse, datetime as dt, html, json, os, random, re, smtplib, ssl, sys, time
import urllib.error, urllib.parse, urllib.request
from collections import Counter, deque
from email.message import EmailMessage
from email.utils import formataddr, formatdate, make_msgid

# ───────── Cấu hình cố định (không phải bí mật) ─────────
LARK = "https://open.larksuite.com/open-apis"
BASE = "KA9cbZs5cazTihsQKLnjh7pmpJc"            # TUỆ GIANG CRM
T_DS, V_DS = "tbl17gc9wxwanssF", "vewRrhgeTz"    # 14.1 Danh sách Email Nuôi Dưỡng
T_THU = "tblc9NtGeSj1SiGJ"                       # 14.2 Chiến dịch Email 365 ngày
T_HUY = "tblEo1m5cM3MLbIX"                       # 14.6 Danh sách hủy nhận mail
T_LOI = "tblWd60HE3mTlSLf"                       # 14.8 Danh sách Email lỗi
COT_DA_GUI = "Lá đã gửi gần nhất"
VN = dt.timezone(dt.timedelta(hours=7))

LOI_VINH_VIEN = ("invalid recipient", "recipient domain", "account is disabled")
NGUONG_HOP_DAY = 7            # "Mailbox is full" từ 7 lần trở lên ⇒ thôi gửi
GIAN_CACH = (2.5, 4.0)        # giây nghỉ ngẫu nhiên giữa 2 thư (~30 thư/100 giây)
TRAN_100S = 100               # chốt cứng: tối đa 100 thư trong 100 giây (Lark cho 200)
TRAN_NGAY = 750               # Lark giới hạn 800/ngày, chừa biên an toàn
MOI_KET_NOI = 80              # mở lại kết nối SMTP sau mỗi 80 thư
GHI_MOI = 20                  # ghi ngược Lark sau mỗi 20 thư
LOI_LIEN_TIEP_DUNG = 8        # lỗi liên tiếp quá mức này ⇒ dừng hẳn, tránh bị khoá
EMAIL_HOP_LE = re.compile(r"^[^@\s]+@[^@\s]+\.[A-Za-z]{2,}$")


try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass


def log(*a):
    print(*a, flush=True)


# ───────── Lark ─────────
class Lark:
    def __init__(self, app_id, secret):
        r = self._goi("POST", "/auth/v3/tenant_access_token/internal",
                      {"app_id": app_id, "app_secret": secret}, auth=False)
        if r.get("code") != 0:
            raise SystemExit(f"Lark không cấp vé: {r.get('code')} {r.get('msg')}")
        self.tok = r["tenant_access_token"]          # một vé cho cả lượt chạy

    def _goi(self, method, path, body=None, auth=True):
        url = path if path.startswith("http") else LARK + path
        data = json.dumps(body).encode("utf-8") if body is not None else None
        for lan in range(7):
            req = urllib.request.Request(url, data=data, method=method)
            req.add_header("Content-Type", "application/json; charset=utf-8")
            if auth:
                req.add_header("Authorization", f"Bearer {self.tok}")
            try:
                with urllib.request.urlopen(req, timeout=60) as resp:
                    r = json.loads(resp.read().decode("utf-8"))
            except urllib.error.HTTPError as e:
                try:
                    r = json.loads(e.read().decode("utf-8"))
                except Exception:
                    r = {"code": e.code, "msg": str(e)}
            except Exception as e:
                r = {"code": -1, "msg": str(e)}
            if r.get("code") in (1254290, 1254291, 429, -1, 500, 502, 503, 504):
                time.sleep(2 + 3 * lan)
                continue
            return r
        return r

    def doc_het(self, table, view=None, automatic=False):
        rows, pt = [], None
        while True:
            q = {"page_size": 500}
            if view: q["view_id"] = view
            if automatic: q["automatic_fields"] = "true"
            if pt: q["page_token"] = pt
            r = self._goi("GET", f"/bitable/v1/apps/{BASE}/tables/{table}/records?" + urllib.parse.urlencode(q))
            if r.get("code") != 0:
                raise SystemExit(f"Không đọc được bảng {table}: {r.get('code')} {r.get('msg')}")
            rows += r["data"].get("items") or []
            if not r["data"].get("has_more"):
                return rows
            pt = r["data"]["page_token"]
            time.sleep(0.3)

    def ghi(self, table, cap_nhat):
        """cap_nhat: {record_id: {cột: giá trị}} → True nếu Lark nhận đủ."""
        items = [{"record_id": k, "fields": v} for k, v in cap_nhat.items()]
        for i in range(0, len(items), 400):
            r = self._goi("POST", f"/bitable/v1/apps/{BASE}/tables/{table}/records/batch_update",
                          {"records": items[i:i + 400]})
            if r.get("code") != 0:
                log(f"  ⚠ Lark từ chối ghi: {r.get('code')} {r.get('msg')}")
                return False
        return True

    def co_cot(self, table, ten):
        r = self._goi("GET", f"/bitable/v1/apps/{BASE}/tables/{table}/fields?page_size=100")
        return any(f.get("field_name") == ten for f in (r.get("data") or {}).get("items") or [])


def chu(v):
    """Lấy chữ từ mọi kiểu ô của Lark (văn bản, tra cứu, công thức, chọn)."""
    if v is None: return ""
    if isinstance(v, str): return v
    if isinstance(v, bool): return "1" if v else ""
    if isinstance(v, (int, float)): return str(v)
    if isinstance(v, list): return "".join(chu(x) for x in v)
    if isinstance(v, dict):
        for k in ("value", "text", "name", "link"):
            if k in v: return chu(v[k])
    return str(v)


# ───────── Thư ─────────
KHUON_HTML = """<!DOCTYPE html>
<html lang="vi" xmlns="http://www.w3.org/1999/xhtml">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width">
  <meta http-equiv="X-UA-Compatible" content="IE=edge">
  <meta name="x-apple-disable-message-reformatting">
  <meta name="format-detection" content="telephone=no,address=no,email=no,date=no,url=no">
  <meta name="color-scheme" content="light">
  <meta name="supported-color-schemes" content="light">
  <link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Open+Sans:wght@400;700&display=swap">
  <style>
    html, body {{ margin: 0 auto !important; padding: 0 !important; height: 100% !important; width: 100% !important; word-break: break-word; }}
    .paragraph {{ font-family: 'Open Sans', sans-serif; font-size: 15px; line-height: 30px; color: #5f5f5f; }}
  </style>
</head>
<body width="100%" style="background-color: #F5F6F8; margin: 0; padding: 0;">
  <center style="width: 100%; background-color: #F5F6F8;">
    <table align="center" cellspacing="0" cellpadding="0" border="0" width="640" style="margin: auto; max-width: 100%;" class="contentMainTable">
      <tr><td style="height: 50px; background-color: #F5F6F8;"></td></tr>
      <tr>
        <td style="padding: 20px; background-color: #ffffff;" class="paragraph">
          {noi_dung}
        </td>
      </tr>
      <tr><td style="padding: 20px; background-color: #ffffff;" class="paragraph">&nbsp;</td></tr>
    </table>
  </center>
{pixel}
</body>
</html>"""


def dung_thu(la, ten, den, ma_kh, day, tracking, tien_to=""):
    ten = (ten or "").strip() or "Bạn"
    tieu_de = tien_to + la["tieu_de"].replace("{customer_name}", ten)
    than = la["noi_dung"].replace("{customer_name}", ten).replace("\r\n", "\n")
    than_html = html.escape(than, quote=False).replace("\n", "<br>")
    pixel = ""
    if tracking and ma_kh:
        q = urllib.parse.urlencode({"customerCode": ma_kh, "date": f"Day {day}"}, quote_via=urllib.parse.quote)
        pixel = f'<img src="{html.escape(tracking)}?{html.escape(q)}" width="1" height="1" style="display:none;opacity:0;" alt="" />'
    m = EmailMessage()
    m["Subject"] = tieu_de
    m["From"] = formataddr(("Tuệ Giang", os.environ["SMTP_USER"]))
    m["To"] = den
    m["Date"] = formatdate(localtime=False)
    m["Message-ID"] = make_msgid(domain=os.environ["SMTP_USER"].split("@")[-1])
    m.set_content(than)
    m.add_alternative(KHUON_HTML.format(noi_dung=than_html, pixel=pixel), subtype="html")
    return m


class HopGui:
    """Một kết nối SMTP, tự giãn nhịp và tự mở lại."""
    def __init__(self):
        self.s, self.da_gui_ket_noi, self.moc = None, 0, deque()

    def _mo(self):
        self.dong()
        self.s = smtplib.SMTP_SSL(os.environ.get("SMTP_HOST", "smtp.larksuite.com"), 465,
                                  context=ssl.create_default_context(), timeout=60)
        self.s.login(os.environ["SMTP_USER"], os.environ["SMTP_PASSWORD"])
        self.da_gui_ket_noi = 0

    def dong(self):
        if self.s:
            try: self.s.quit()
            except Exception: pass
        self.s = None

    def _giu_nhip(self):
        bay_gio = time.time()
        while self.moc and bay_gio - self.moc[0] > 100:
            self.moc.popleft()
        if len(self.moc) >= TRAN_100S:
            cho = 100 - (bay_gio - self.moc[0]) + 1
            log(f"  … chạm trần {TRAN_100S} thư/100 giây, nghỉ {cho:.0f} giây")
            time.sleep(cho)

    def gui(self, msg):
        self._giu_nhip()
        if self.s is None or self.da_gui_ket_noi >= MOI_KET_NOI:
            self._mo()
        try:
            self.s.send_message(msg)
        except (smtplib.SMTPServerDisconnected, smtplib.SMTPConnectError, OSError):
            self._mo()
            self.s.send_message(msg)
        self.da_gui_ket_noi += 1
        self.moc.append(time.time())
        time.sleep(random.uniform(*GIAN_CACH))


# ───────── Chính ─────────
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--che-do", choices=["thu", "gui-thu", "that"], default="thu")
    ap.add_argument("--toi", help="địa chỉ nhận thư thử (chế độ gui-thu)")
    ap.add_argument("--so", type=int, default=3, help="số thư thử")
    a = ap.parse_args()

    che_do = a.che_do
    if che_do == "that" and os.environ.get("BAT_GUI_THAT", "").strip() != "1":
        log("🔒 Gửi thật đang KHOÁ (biến BAT_GUI_THAT chưa bằng 1) ⇒ chỉ chạy khan.")
        che_do = "thu"

    hom_nay = dt.datetime.now(VN).date()
    khoa_hom_nay = hom_nay.isoformat()
    log(f"▶ {khoa_hom_nay} · chế độ: {che_do}")

    lk = Lark(os.environ["LARK_APP_ID"], os.environ["LARK_APP_SECRET"])
    if not lk.co_cot(T_DS, COT_DA_GUI):
        raise SystemExit(f"Bảng 14.1 thiếu cột '{COT_DA_GUI}'.")

    # 365 lá thư
    thu = {}
    for r in lk.doc_het(T_THU):
        f = r["fields"]
        try: n = int(float(chu(f.get("Ngày"))))
        except ValueError: continue
        thu[n] = {"tieu_de": chu(f.get("Tiêu đề mail")).strip(), "noi_dung": chu(f.get("Nội dung"))}
    thieu = [n for n in range(365) if n not in thu or not thu[n]["tieu_de"] or len(thu[n]["noi_dung"]) < 100]
    if thieu:
        raise SystemExit(f"Bảng 14.2 thiếu/rỗng lá: {thieu[:20]} — dừng để không gửi thư hỏng.")
    log(f"  14.2: đủ 365 lá")

    # Danh sách loại trừ
    huy = {chu(r["fields"].get("Email")).strip().lower() for r in lk.doc_het(T_HUY)}
    vinh_vien, hop_day = set(), Counter()
    for r in lk.doc_het(T_LOI):
        f = r["fields"]
        mail = chu(f.get("Mail")).strip().lower()
        ly = chu(f.get("Lý do")).lower()
        if not mail: continue
        if any(k in ly for k in LOI_VINH_VIEN): vinh_vien.add(mail)
        elif "mailbox is full" in ly: hop_day[mail] += 1
    day_lien = {m for m, c in hop_day.items() if c >= NGUONG_HOP_DAY}
    log(f"  loại trừ: huỷ nhận {len(huy)} · lỗi vĩnh viễn {len(vinh_vien)} · hộp đầy ≥{NGUONG_HOP_DAY} lần {len(day_lien)}")

    # Người nhận
    dong = lk.doc_het(T_DS, view=V_DS)
    dem = Counter()
    lech_cong_thuc = 0
    ung_vien = []            # (email, day, rec)
    trang_thai_moi = {}      # record_id → chuỗi trạng thái mới (chỉ ghi khi đổi)
    for r in dong:
        f = r["fields"]
        rid = r["record_id"]
        cu = chu(f.get(COT_DA_GUI))
        bd = f.get("Ngày bắt đầu")
        if not bd:
            dem["không có ngày bắt đầu"] += 1; continue
        day = (hom_nay - dt.datetime.fromtimestamp(int(bd) / 1000, VN).date()).days
        m = re.search(r"(\d+)", chu(f.get("Chuỗi Email")))
        if m and int(m.group(1)) != day: lech_cong_thuc += 1
        if day < 0 or day > 364:
            dem["đã xong 365 ngày"] += 1; continue
        if cu.startswith(khoa_hom_nay):
            dem["đã gửi hôm nay rồi"] += 1; continue
        email = chu(f.get("Email")).strip().lower()
        ly_do = None
        if not email: ly_do = "Bỏ qua: không có email"
        elif not EMAIL_HOP_LE.match(email): ly_do = "Bỏ qua: email sai dạng"
        elif email in huy: ly_do = "Bỏ qua: đã huỷ nhận"
        elif email in vinh_vien: ly_do = "Bỏ qua: địa chỉ lỗi vĩnh viễn"
        elif email in day_lien: ly_do = "Bỏ qua: hộp thư đầy liên tục"
        if ly_do:
            dem[ly_do] += 1
            if cu != ly_do: trang_thai_moi[rid] = ly_do
            continue
        ung_vien.append((email, day, r))

    # Email trùng: mỗi địa chỉ 1 lá/ngày — giữ dòng đi xa nhất
    theo_mail = {}
    for email, day, r in ung_vien:
        theo_mail.setdefault(email, []).append((day, r))
    ke_hoach, dong_trung = [], []
    for email, ds in theo_mail.items():
        ds.sort(key=lambda x: -x[0])
        ke_hoach.append((email, ds[0][0], ds[0][1]))
        dong_trung += [x[1] for x in ds[1:]]
    dem["trùng email (gộp)"] = len(dong_trung)
    # giữ thứ tự bảng để dễ đối chiếu
    thu_tu = {r["record_id"]: i for i, r in enumerate(dong)}
    ke_hoach.sort(key=lambda x: thu_tu[x[2]["record_id"]])

    log(f"  14.1: {len(dong)} dòng · cần gửi hôm nay: {len(ke_hoach)} · lệch công thức Day: {lech_cong_thuc}")
    for k, v in sorted(dem.items()):
        log(f"     - {k}: {v}")

    tom_tat = {"ngay": khoa_hom_nay, "che_do": che_do, "tong_dong": len(dong), "can_gui": len(ke_hoach),
               "da_gui": 0, "loi": 0, "chua_gui_do_tran_ngay": 0, "bo_qua": dict(dem),
               "lech_cong_thuc_day": lech_cong_thuc}

    if che_do == "thu":
        log("✓ Chạy khan xong — không gửi, không ghi.")
        return ket_thuc(tom_tat)

    tracking = os.environ.get("TRACKING_URL", "").strip()
    hop = HopGui()

    if che_do == "gui-thu":
        toi = a.toi or os.environ["SMTP_USER"]
        for email, day, r in ke_hoach[: a.so]:
            f = r["fields"]
            msg = dung_thu(thu[day], chu(f.get("Họ và tên")), toi, None, day, None, tien_to="[THỬ] ")
            hop.gui(msg)
            tom_tat["da_gui"] += 1
            log(f"  ✓ thư thử Day {day}")
        hop.dong()
        return ket_thuc(tom_tat)

    # ── GỬI THẬT ──
    if trang_thai_moi:
        lk.ghi(T_DS, {k: {COT_DA_GUI: v} for k, v in trang_thai_moi.items()})
    gio_ghi, loi_lien = {}, 0
    for rr in dong_trung:
        gio_ghi[rr["record_id"]] = {COT_DA_GUI: f"{khoa_hom_nay} | gộp: email trùng dòng khác"}

    def day_len():
        if gio_ghi and not lk.ghi(T_DS, gio_ghi):
            raise SystemExit("⛔ Không ghi được vào Lark ⇒ dừng gửi để lần chạy lại không gửi trùng.")
        gio_ghi.clear()

    try:
        for i, (email, day, r) in enumerate(ke_hoach):
            if tom_tat["da_gui"] >= TRAN_NGAY:
                tom_tat["chua_gui_do_tran_ngay"] = len(ke_hoach) - i
                log(f"  ⛔ chạm trần {TRAN_NGAY} thư/ngày, còn {len(ke_hoach) - i} người để mai")
                break
            f = r["fields"]
            msg = dung_thu(thu[day], chu(f.get("Họ và tên")), email, chu(f.get("Mã Khách Hàng")).strip(), day, tracking)
            try:
                hop.gui(msg)
                tom_tat["da_gui"] += 1
                loi_lien = 0
                gio_ghi[r["record_id"]] = {COT_DA_GUI: f"{khoa_hom_nay} | Day {day} | Lá {day + 1}"}
            except smtplib.SMTPRecipientsRefused:
                tom_tat["loi"] += 1
                gio_ghi[r["record_id"]] = {COT_DA_GUI: f"{khoa_hom_nay} | Lỗi: máy chủ từ chối người nhận"}
            except smtplib.SMTPResponseException as e:
                tom_tat["loi"] += 1; loi_lien += 1
                log(f"  ✗ SMTP {e.smtp_code} ở thư thứ {i + 1}")
                if "frequency" in str(e.smtp_error).lower():
                    log("  … Lark báo gửi quá nhanh, nghỉ 5 phút"); time.sleep(300)
            except Exception as e:
                tom_tat["loi"] += 1; loi_lien += 1
                log(f"  ✗ lỗi ở thư thứ {i + 1}: {type(e).__name__}")
            if loi_lien >= LOI_LIEN_TIEP_DUNG:
                log("  ⛔ lỗi liên tiếp quá nhiều ⇒ dừng để bảo vệ hộp thư"); break
            if len(gio_ghi) >= GHI_MOI:
                day_len()
            if (i + 1) % 50 == 0:
                log(f"  … đã gửi {tom_tat['da_gui']}/{len(ke_hoach)}")
    finally:
        try: day_len()
        finally: hop.dong()

    log(f"✓ Xong: gửi {tom_tat['da_gui']} · lỗi {tom_tat['loi']}")
    bao_cao_hop_thu(tom_tat)
    return ket_thuc(tom_tat)


def bao_cao_hop_thu(t):
    """Gửi 1 thư tóm tắt về chính hộp thư gửi (không chứa thông tin khách)."""
    try:
        m = EmailMessage()
        m["Subject"] = f"[Máy gửi thư] {t['ngay']}: đã gửi {t['da_gui']}/{t['can_gui']} · lỗi {t['loi']}"
        m["From"] = formataddr(("Máy gửi thư nuôi dưỡng", os.environ["SMTP_USER"]))
        m["To"] = os.environ["SMTP_USER"]
        m.set_content(json.dumps(t, ensure_ascii=False, indent=2))
        hop = HopGui(); hop.gui(m); hop.dong()
    except Exception as e:
        log(f"  (không gửi được thư báo cáo: {type(e).__name__})")


def ket_thuc(t):
    os.makedirs("nhip", exist_ok=True)
    with open("nhip/lan-chay-cuoi.json", "w", encoding="utf-8") as fh:
        json.dump(t, fh, ensure_ascii=False, indent=2)
    tom = os.environ.get("GITHUB_STEP_SUMMARY")
    if tom:
        with open(tom, "a", encoding="utf-8") as fh:
            fh.write(f"### Máy gửi thư nuôi dưỡng — {t['ngay']} ({t['che_do']})\n\n")
            fh.write(f"- Cần gửi: **{t['can_gui']}** · Đã gửi: **{t['da_gui']}** · Lỗi: **{t['loi']}**\n")
            for k, v in t["bo_qua"].items():
                fh.write(f"- {k}: {v}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
