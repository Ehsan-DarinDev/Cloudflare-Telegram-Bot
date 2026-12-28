import json
import os
import secrets
import socket
import tempfile
from concurrent.futures import ThreadPoolExecutor
import re
import time
from functools import partial
from pathlib import Path
from urllib.request import Request, urlopen
from urllib.error import HTTPError
from urllib.parse import urlencode

CONFIG = Path("/etc/cftelegram/.env")


def read_env(text):
    values = {}
    for line in text.splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        key, sep, value = line.partition("=")
        key = key.strip()
        if not sep or key in values:
            raise ValueError
        values[key] = value.strip()
    token = values.pop("BOT_TOKEN", "")
    admin = values.pop("ADMIN_CHAT_ID", "")
    result = {"accounts": {}}
    if token or admin:
        num, _, secret = token.partition(":")
        if not (num.isdecimal() and secret and secret.replace("_","a").replace("-","a").isalnum()
                and token.isascii() and admin.isdecimal() and int(admin)>0):
            raise ValueError
        result.update(token=token, admin=int(admin))
    for key in list(values):
        if not key.startswith("CF_NAME_"):
            continue
        i = key[8:]
        name = values.pop(key)
        api = values.pop("CF_TOKEN_" + i, "")
        if not i.isdecimal() or not name or len(name)>48 or not name.isprintable() or name in result["accounts"]:
            raise ValueError
        if not api or not api.isascii() or not api.isprintable() or " " in api:
            raise ValueError
        result["accounts"][name] = api
    if values:
        raise ValueError
    return result
FIELDS = "type name content ttl proxied priority data comment tags settings".split()


class Problem(Exception):
    retry_after = 0


def request(url, method, body, headers=None):
    raw = json.dumps(body).encode() if body is not None else None
    req = Request(url, raw, {"Content-Type": "application/json", **(headers or {})}, method=method)
    try:
        with urlopen(req, timeout=40) as response:
            result = json.load(response)
    except HTTPError as exc:
        try:
            result = json.load(exc)
        except ValueError:
            raise Problem(f"HTTP {exc.code}")
    if result.get("errors") or not result.get("success", result.get("ok", "data" in result)):
        errors = result.get("errors") or []
        error = Problem(str(errors[0].get("message") if errors else result.get("description", "API error"))[:400])
        error.retry_after = (result.get("parameters") or {}).get("retry_after",0)
        raise error
    return result


def dump(data):
    return json.dumps(data, ensure_ascii=False, indent=2)


def atomic_write(path, text):
    stream = tempfile.NamedTemporaryFile(dir=path.parent, mode="w", encoding="utf8", delete=False)
    temp = Path(stream.name)
    try:
        with stream:
            stream.write(text)
            stream.flush()
            os.fsync(stream.fileno())
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)


def read_many(fetch, items):
    # Only independent reads. Keep zone order and never retry writes.
    if len(items) < 2:
        return list(map(fetch, items))
    with ThreadPoolExecutor(max_workers=3) as pool:
        return list(pool.map(fetch, items))


def service_status(message, ready=False):
    address = os.getenv("NOTIFY_SOCKET")
    if not address:
        return
    if address.startswith("@"):
        address = "\0" + address[1:]
    payload = ("READY=1\n" if ready else "") + "STATUS=" + message
    with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as sock:
        sock.sendto(payload.encode(), address)


class Bot:
    def __init__(self, config):
        self.state = Path(os.environ["STATE_DIRECTORY"]) if os.getenv("STATE_DIRECTORY") else None
        self.lang = "fa"
        if self.state and (self.state/"language").is_file():
            if (self.state/"language").read_text().strip() == "en":
                self.lang = "en"
        self.config = config
        self.admin = config["admin"]
        self.buttons = {}
        self.menu_id = None
        self.edit_id = None
        self.pending = None
        self.account = None

    def tg(self, method, **body):
        return request("https://api.telegram.org/bot" + self.config["token"] + "/" + method,
                       "POST", body)["result"]

    def cf(self, path, method="GET", body=None, **params):
        token = self.config["accounts"][self.account]
        url = "https://api.cloudflare.com/client/v4/zones" + path
        if params:
            url += "?" + urlencode(params)
        return request(url, method, body, {"Authorization": "Bearer " + token})

    def screen(self, text, actions=(), pending=None, page=0):
        if len(text) > 3900:
            pages = (len(text)+3499)//3500
            jump = partial(self.screen, text, tuple(actions), pending)
            nav = []
            if page:
                nav.append((self.tr("◀ قبلی", "◀ Previous"), partial(jump,page-1)))
            if page+1 < pages:
                nav.append((self.tr("بعدی ▶", "Next ▶"), partial(jump,page+1)))
                actions = ()
                pending = None
            actions = nav + list(actions)
            text = self.tr(f"صفحه {page+1} از {pages}\n\n", f"Page {page+1} of {pages}\n\n")+text[page*3500:(page+1)*3500]
        self.buttons.clear()
        self.pending = pending
        self.expires = time.monotonic() + 300
        rows = []
        for label, fn in list(actions) + ([] if text.startswith("☁") else [(self.tr("🏠 خانه", "🏠 Home"), self.home)]):
            key = secrets.token_hex(10)
            self.buttons[key] = fn
            button = {"text": label[:60], "callback_data": key}
            if rows and len(rows[-1])==1 and len(rows[-1][0]["text"])<=19 and len(label)<=19 and not label.startswith(("🏠","‹")) and not rows[-1][0]["text"].startswith("‹"):
                rows[-1].append(button)
            else:
                rows.append([button])
        payload = dict(chat_id=self.admin, text=text, link_preview_options={"is_disabled": True},
                       reply_markup={"inline_keyboard": rows})
        if self.edit_id:
            try:
                self.tg("editMessageText",message_id=self.edit_id,**payload)
                self.menu_id = self.edit_id
                return
            except Problem as exc:
                reason = str(exc).lower()
                if "message is not modified" in reason:
                    return
                if not any(s in reason for s in ("message to edit not found","can't be edited","cannot be edited")):
                    raise
        previous = self.menu_id
        sent = self.tg("sendMessage", **payload)
        self.menu_id = sent.get("message_id") if isinstance(sent,dict) else None
        self.edit_id = self.menu_id
        if previous and previous != self.menu_id:
            try:
                self.tg("editMessageReplyMarkup",chat_id=self.admin,message_id=previous,
                        reply_markup={"inline_keyboard":[]})
            except Exception:
                pass  # Previous keyboard is already invalid locally.

    def handle(self, update):
        cb = update.get("callback_query", {})
        msg = cb.get("message", {}) if cb else update.get("message", {})
        chat = msg.get("chat", {})
        if (chat.get("type") != "private" or chat.get("id") != self.admin
                or (cb or msg).get("from", {}).get("id") != self.admin):
            return
        text = msg.get("text", "").strip()
        self.edit_id = None
        if cb:
            action = self.buttons.get(cb.get("data"))
            stale = not action or (self.menu_id and msg.get("message_id") != self.menu_id)
            alert = {"text":self.tr("این دکمه قدیمی است. از آخرین منو یا /start استفاده کنید.", "This button has expired. Use the latest menu or /start.")} if stale else {}
            try:
                self.tg("answerCallbackQuery", callback_query_id=cb["id"], **alert)
            except Problem as exc:
                if "query is too old" in str(exc).lower() or "query id is invalid" in str(exc).lower():
                    return
                raise
            if stale:
                return
            self.edit_id = msg.get("message_id")
        elif text == "/language":
            return self.language()
        elif text and text not in ("/start","/cancel") and self.pending:
            action = partial(self.pending, text)
        else:
            return self.home()
        if not action or time.monotonic() > self.expires:
            return self.home()
        self.buttons.clear()
        self.pending = None
        action()

    def tr(self, fa, en):
        return en if self.lang == "en" else fa

    def language(self):
        def choose(code):
            if self.state:
                atomic_write(self.state/"language", code)
            self.lang = code
            self.home()
        self.screen("🌐 زبان را انتخاب کنید / Choose a language",
                    [("فارسی", partial(choose, "fa")), ("English", partial(choose, "en"))])

    def home(self):
        def search():
            self.screen(self.tr("بخشی از نام دامنه را بفرستید.", "Send part of the domain name."),pending=self.directory)
        self.screen(self.tr("☁️  مدیریت کلودفلر\n\nحساب را انتخاب کنید یا در همه حساب‌ها جستجو کنید.", "☁️  Cloudflare Manager\n\nSelect an account or search across all accounts."), [
            ("👤 "+name, partial(self.zones, name)) for name in self.config["accounts"]]+[
            ("🌐 فارسی / English",self.language),
            (self.tr("🔎 جستجوی دامنه", "🔎 Find domain"),search),(self.tr("🕘 تاریخچه", "🕘 History"),self.history),(self.tr("📡 سلامت حساب‌ها", "📡 Account health"),self.health),
            (self.tr("🔔 اعلان‌ها", "🔔 Notifications"),self.notifications),(self.tr("📖 راهنما", "📖 Help"),self.guide)])

    def guide(self):
        self.screen(self.tr("حساب ← دامنه ← رکوردهای DNS\nبرای ریشه @ و برای زیردامنه نام کوتاه بفرستید.\n\n"
                    "🟢 فعال در کلودفلر\n🟡 در انتظار یا غیرفعال\n"
                    "تغییر گروهی فقط روی حساب انتخابی اعمال می‌شود.\n"
                    "برای بازیابی، در منوی دامنه یک نسخه را انتخاب کنید و تفاوت‌ها را بخوانید.\n"
                    "زمان گزارش‌ها UTC است. دکمه‌های آخرین پیام تا ۵ دقیقه فعال‌اند. /start برای شروع دوباره.", "Account → Domain → DNS records\nUse @ for the root or a short subdomain name.\n\n🟢 Active on Cloudflare\n🟡 Pending or inactive\nBulk changes apply to the selected account only.\nTo restore DNS, choose a snapshot in the domain menu and review the differences.\nReport times are UTC. The latest menu stays active for 5 minutes. Use /start to begin again."))

    def notifications(self):
        flag = self.state/"watch"
        def toggle():
            if flag.exists():
                flag.unlink()
            else:
                flag.write_text("{}")
                self.notify()
            self.notifications()
        self.screen(self.tr("هر ۱۵ دقیقه وضعیت دامنه‌ها در کلودفلر بررسی می‌شود. تغییر وضعیت و خلاصه روزانه ارسال می‌شود. این بررسی دسترسی HTTP سایت را نمی‌سنجد.", "Cloudflare zone status is checked every 15 minutes. You will receive status changes and a daily summary. This does not check website uptime."),
                    [(self.tr("خاموش کردن اعلان‌ها", "Disable alerts") if flag.exists() else self.tr("فعال کردن اعلان‌ها", "Enable alerts"),toggle)])

    def notify(self):
        flag = self.state/"watch"
        if not flag.exists():
            return
        saved = self.account
        previous = json.loads(flag.read_text())
        today = time.strftime("%Y-%m-%d",time.gmtime())
        current = {}
        try:
            for a in self.config["accounts"]:
                self.account = a
                try:
                    for z in self.all_items():
                        current[a+" / "+z["name"]] = "paused" if z.get("paused") else z["status"]
                except Exception:
                    current[a+" / API"] = self.tr("خطای اتصال", "Connection error")
                    current.update({k:v for k,v in previous.get("zones",{}).items() if k.startswith(a+" / ") and not k.endswith(" / API")})
        finally:
            self.account = saved
        was = previous.get("zones",{})
        lines = []
        if previous.get("day")!=today:
            lines.append(self.tr(f"📡 {today} UTC • فعال: {list(current.values()).count('active')}", f"📡 {today} UTC • Active: {list(current.values()).count('active')}"))
            lines.extend(k+" • "+v for k,v in current.items() if v!="active")
        if previous:
            lines.extend(k+" • "+was.get(k,"—")+" → "+current.get(k,self.tr("خارج از فهرست", "No longer listed"))
                         for k in sorted(set(current)|set(was)) if current.get(k)!=was.get(k))
        if lines:
            self.tg("sendMessage",chat_id=self.admin,text="\n".join(lines)[:3800])
        tmp = flag.with_suffix(".tmp")
        tmp.write_text(dump(dict(day=today,zones=current)))
        tmp.replace(flag)

    def health(self):
        saved = self.account
        lines = []
        for name in self.config["accounts"]:
            self.account = name
            try:
                zones = self.all_items()
                active = sum(z["status"]=="active" and not z.get("paused") for z in zones)
                lines.append(self.tr(f"{name} • {active} فعال از {len(zones)}", f"{name} • {active} active out of {len(zones)}"))
                lines.extend(z["name"]+" • "+("paused" if z.get("paused") else z["status"]) for z in zones if z["status"]!="active" or z.get("paused"))
            except Exception:
                lines.append(name+self.tr(" • خطای اتصال", " • Connection error"))
        self.account = saved
        self.screen(self.tr("وضعیت دامنه‌ها در کلودفلر\n", "Cloudflare zone status\n")+"\n".join(lines))

    def zones(self, account, page=1):
        self.account = account
        data = self.cf("", page=page, per_page=10)
        targets = {z["account"]["id"]: z["account"].get("name") or account
                   for z in data["result"] if z.get("account", {}).get("id")}
        actions = [(self.tr("➕ افزودن دامنه", "➕ Add domain"), partial(self.add_zone, targets)),(self.tr("🛠 تغییر گروهی", "🛠 Bulk changes"),self.bulk)]
        actions.extend((("🟢 " if z.get("status")=="active" and not z.get("paused") else "🟡 ")+z["name"], partial(self.zone, z)) for z in data["result"])
        self.pages(actions, data, page, partial(self.zones, account))
        self.screen(self.tr(f"{account} | دامنه‌ها | صفحه {page}", f"{account} | Domains | Page {page}"), actions)

    def add_zone(self, targets):
        if len(targets) == 1:
            return self.ask_domain(*next(iter(targets.items())))
        options = [(name + " • " + aid[-6:], partial(self.ask_domain, aid, name))
                   for aid, name in targets.items()]
        self.screen(self.tr("حساب مقصد را انتخاب کنید یا Account ID کلودفلر را بفرستید.", "Select the target account or send a Cloudflare Account ID."),
                    options, self.custom_target)

    def custom_target(self, aid):
        if not re.fullmatch("[a-fA-F0-9]{32}", aid):
            raise Problem(self.tr("Account ID باید ۳۲ کاراکتر هگز باشد.", "The Account ID must contain 32 hexadecimal characters."))
        self.ask_domain(aid, self.account)

    def ask_domain(self, aid, name):
        self.screen(self.tr(f"حساب مقصد: {name} • {aid[-6:]}\nنام دامنه را بدون https یا مسیر بفرستید.\nexample.com", f"Target: {name} • {aid[-6:]}\nSend the domain without a protocol or path.\nexample.com"),
                    [(self.tr("لغو", "Cancel"), partial(self.zones, self.account))], partial(self.preview_zone, aid, name))

    def preview_zone(self, aid, name, text):
        domain = (text[:-1] if text.endswith(".") else text).lower()
        try:
            domain = domain.encode("idna").decode("ascii")
        except UnicodeError:
            domain = ""
        if (len(domain)>253 or "." not in domain or domain.split(".")[-1].isdigit()
                or not all(re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", part)
                           for part in domain.split("."))):
            self.screen(self.tr("نام دامنه معتبر نیست. دوباره بفرستید.\nexample.com", "Invalid domain. Try again.\nexample.com"),
                        pending=partial(self.preview_zone, aid, name))
            return
        def create():
            try:
                zone = self.cf("", "POST", {"name":domain, "account":{"id":aid}, "type":"full"})["result"]
            except Problem as error:
                raise Problem(str(error) + self.tr("\nاگر خطای دسترسی است، مجوز Zone Edit را بررسی کنید.", "\nFor permission errors, check Zone Edit access."))
            self.log(self.tr("افزودن دامنه ", "Added domain ")+domain)
            ns = "\n".join(zone.get("name_servers") or []) or self.tr("هنوز اعلام نشده", "Not available yet")
            self.screen(self.tr(f"✅ {domain} به کلودفلر اضافه شد.\nوضعیت: {zone.get('status','pending')}\n"
                        f"Nameservers:\n{ns}\nابتدا رکوردهای DNS را بررسی کنید، سپس نیم‌سرورها را نزد ثبت‌کننده تغییر دهید.", f"✅ Added {domain} to Cloudflare.\nStatus: {zone.get('status','pending')}\nNameservers:\n{ns}\nCheck your DNS records before updating nameservers at your registrar."),
                        [(self.tr("مدیریت دامنه", "Manage domain"), partial(self.zone, zone)), (self.tr("دامنه‌ها", "Domains"), partial(self.zones, self.account))])
        self.screen(self.tr(f"افزودن دامنه به کلودفلر\n{domain}\n{name}\n{aid}\nاین کار خرید دامنه نیست.", f"Add domain to Cloudflare\n{domain}\n{name}\n{aid}\nThis does not register or purchase the domain."),
                    [(self.tr("✅ تأیید افزودن", "✅ Confirm addition"), create), (self.tr("لغو", "Cancel"), partial(self.zones, self.account))])

    def pages(self, actions, data, page, fn):
        if page > 1:
            actions.append((self.tr("قبلی", "Previous"), partial(fn, page-1)))
        if data["result_info"]["total_pages"] > page:
            actions.append((self.tr("بعدی", "Next"), partial(fn, page+1)))

    def zone(self, zone):
        self.base = "/" + zone["id"]
        self.domain = zone["name"]
        self.path = self.base + "/dns_records"
        self.details()


    def all_items(self, path=""):
        page = 1
        items = []
        while True:
            data = self.cf(path, page=page, per_page=50)
            items.extend(data["result"])
            if page >= data["result_info"]["total_pages"]:
                return items
            page += 1

    def choose(self, account, z):
        self.account = account
        self.zone(z)

    def directory(self, query="", offset=0):
        found, errors = [], []
        original = self.account
        for name in self.config["accounts"]:
            self.account = name
            try:
                found.extend((name,z) for z in self.all_items() if query.lower() in z["name"])
            except Exception:
                errors.append(name)
        self.account = original
        buttons = [(z["name"]+" · "+a, partial(self.choose,a,z)) for a,z in found[offset:offset+10]]
        for step, label in [(-10,self.tr("قبلی", "Previous")), (10,self.tr("بعدی", "Next"))]:
            if 0 <= offset+step < len(found):
                buttons.append((label,partial(self.directory,query,offset+step)))
        self.screen(self.tr(f"نتیجه جستجو • {len(found)} دامنه", f"Search results • Domains: {len(found)}") + (self.tr("\nخطای اتصال: ", "\nConnection error: ")+", ".join(errors) if errors else ""),buttons)

    def details(self):
        z = self.cf(self.base)["result"]
        ns = "\n".join(z.get("name_servers") or [])
        plan = (z.get("plan") or {}).get("name","—")
        status = "paused" if z.get("paused") else z["status"]
        self.screen(self.tr(f"🌐 {self.domain}\n{self.account}  •  {status}  •  {plan}\n\nنیم‌سرورها\n{ns}", f"🌐 {self.domain}\n{self.account}  •  {status}  •  {plan}\n\nNameservers\n{ns}"), [
            (self.tr("🧩 رکوردهای DNS", "🧩 DNS records"),self.records), (self.tr("🛡 امنیت و SSL", "🛡 Security & SSL"),self.security),
            (self.tr("⚡ کش و توسعه", "⚡ Cache & dev mode"),self.cache), (self.tr("📊 گزارش دیروز", "📊 Yesterday"),self.stats),
            (self.tr("🗂 بکاپ و بازیابی", "🗂 DNS backups"),self.backups), (self.tr("🔄 بررسی وضعیت", "🔄 Refresh status"),self.details),
            (self.tr("🗑 حذف از کلودفلر", "🗑 Remove from Cloudflare"),self.remove_zone), (self.tr("‹ دامنه‌ها", "‹ Domains"),partial(self.zones,self.account))])

    def remove_zone(self):
        def typed(name):
            if name != self.domain:
                raise Problem(self.tr("نام تطابق نداشت. حذف لغو شد.", "Name mismatch. Removal cancelled."))
            def remove():
                if self.cf(self.base)["result"]["name"] != name:
                    raise Problem(self.tr("دامنه تغییر کرده است.", "The domain has changed."))
                self.snapshot(self.base,name,self.all_items(self.path))
                self.cf(self.base,"DELETE")
                self.log(self.tr("حذف دامنه ", "Removed domain ")+name)
                self.screen(self.tr("دامنه از کلودفلر حذف شد.", "Domain removed from Cloudflare."),[(self.tr("دامنه‌ها", "Domains"),partial(self.zones,self.account))])
            self.screen(self.tr("حذف نهایی از کلودفلر؟\n", "Confirm removal from Cloudflare?\n")+self.account+" • "+name+self.tr("\nاین کار ممکن است سایت و ایمیل را قطع کند. بکاپ DNS تنظیمات دامنه را برنمی‌گرداند.", "\nYour website and email may stop working. DNS backups cannot restore zone settings."),
                        [(self.tr("حذف قطعی", "Remove permanently"),remove),(self.tr("لغو", "Cancel"),self.details)])
        self.screen(self.tr("برای حذف از کلودفلر نام کامل دامنه را تایپ کنید.\n", "Type the full domain name to remove it from Cloudflare.\n")+self.domain,[(self.tr("لغو", "Cancel"),self.details)],typed)

    def settings(self, options, back, extra=()):
        buttons, lines = [], [self.domain]
        def fetch(option):
            try:
                return self.cf(self.base+"/settings/"+option[0])["result"]
            except Problem:
                return None
        for (key,title,choices),info in zip(options,read_many(fetch,options)):
            if info is None:
                lines.append(title+self.tr(" • دریافت نشد", " • Unavailable"))
                continue
            value = info["value"]
            lines.append(f"{title}  •  {value}")
            if info.get("editable",True):
                buttons.append((title,partial(self.setting,key,title,value,choices,back)))
        self.screen("\n".join(lines),buttons+list(extra)+[(self.tr("‹ دامنه", "‹ Domain"),self.details)])

    def setting(self,key,title,old,choices,back):
        path = self.base+"/settings/"+key
        def select(value):
            def apply():
                if self.cf(path)["result"]["value"] != old:
                    raise Problem(self.tr("تنظیم از زمان نمایش تغییر کرده است.", "The setting changed since you opened this page."))
                self.cf(path,"PATCH",{"value":value})
                self.log(f"{self.domain} {key} {old} → {value}")
                back()
            self.screen(self.tr(f"{self.domain}\n{title}\n{old} → {value}\nتغییر ممکن است دسترسی کاربران را تغییر دهد.", f"{self.domain}\n{title}\n{old} → {value}\nThis change may affect visitor access."),
                        [(self.tr("تأیید تغییر", "Confirm change"),apply),(self.tr("لغو", "Cancel"),back)])
        self.screen(f"{self.domain}\n{title} • {old}",[(v,partial(select,v)) for v in choices if v!=old]+[(self.tr("بازگشت", "Back"),back)])

    def security(self):
        self.settings([("ssl",self.tr("حالت SSL", "SSL mode"),["strict","full","flexible","off"]),
                       ("always_use_https",self.tr("همیشه HTTPS", "Always Use HTTPS"),["on","off"]),
                       ("security_level",self.tr("سطح امنیت و Under Attack", "Security level & Under Attack"),["under_attack","high","medium","low","essentially_off"])],self.security)

    def cache(self):
        self.settings([("development_mode",self.tr("حالت توسعه", "Development mode"),["on","off"])],self.cache,
                      [(self.tr("پاک کردن یک URL", "Purge one URL"),self.url_prompt),(self.tr("پاک کردن کل کش", "Purge all cache"),self.purge)])

    def url_prompt(self):
        def receive(url):
            from urllib.parse import urlsplit
            parts = urlsplit(url)
            if (parts.scheme not in ("http","https") or not parts.hostname or parts.username or
                    not ("."+parts.hostname).endswith("."+self.domain)):
                raise Problem(self.tr("URL باید متعلق به این دامنه باشد.", "The URL must belong to this domain."))
            self.confirm(self.base+"/purge_cache","POST",{"files":[url]},self.tr("پاک کردن کش", "Purge cache"),self.cache)
        self.screen(self.tr("لینک کامل فایل یا صفحه را بفرستید.", "Send the full URL of the file or page."),[(self.tr("لغو", "Cancel"),self.cache)],receive)

    def stats(self):
        day = time.strftime("%Y-%m-%d",time.gmtime(time.time()-86400))
        query = """query($id:String!, $date:Date!) {viewer {zones(filter:{zoneTag:$id}) {
          httpRequests1dGroups(limit:1,filter:{date:$date}) {sum {requests bytes cachedRequests threats}}}}}"""
        data = request("https://api.cloudflare.com/client/v4/graphql","POST",
                       {"query":query,"variables":{"id":self.base[1:],"date":day}},
                       {"Authorization":"Bearer "+self.config["accounts"][self.account]})
        zones = (data.get("data") or {}).get("viewer",{}).get("zones",[])
        groups = zones[0]["httpRequests1dGroups"] if zones else []
        text = self.tr("گزارشی موجود نیست.", "No data available.")
        if groups:
            s = groups[0]["sum"]
            text = self.tr(f"درخواست‌ها: {s['requests']:,}\nاز کش: {s['cachedRequests']:,}\nترافیک: {s['bytes']/1048576:.2f} MiB\nتهدیدها: {s['threats']:,}", f"Requests: {s['requests']:,}\nCached: {s['cachedRequests']:,}\nTraffic: {s['bytes']/1048576:.2f} MiB\nThreats: {s['threats']:,}")
        self.screen(f"{self.domain} • {day} UTC\n{text}",[(self.tr("بازگشت", "Back"),self.details)])

    def format_activity(self, line):
        # Older versions stored the translated title alongside the domain.
        # Match complete actions only, never replace words in account names.
        stamp, sep, rest = line.partition(" • ")
        account, delim, message = rest.partition(" • ")
        if not sep or not delim:
            return line
        prefix = stamp + sep + account + delim
        for fa, en, label_fa, label_en in (
            ("افزودن دامنه", "Added domain", "دامنه اضافه شد", "Domain added"),
            ("حذف دامنه", "Removed domain", "دامنه حذف شد", "Domain removed"),
            ("بکاپ", "Backup", "بکاپ DNS ذخیره شد", "DNS backup saved"),
        ):
            for title in (fa, en):
                if message.startswith(title+" "):
                    return prefix+message[len(title)+1:]+" • "+self.tr(label_fa,label_en)
        domain, space, action = message.partition(" ")
        if not space:
            return line
        for fa, en, label_fa, label_en in (
            ("افزودن","add","رکورد DNS اضافه شد","DNS record added"),
            ("حذف","delete","رکورد DNS حذف شد","DNS record deleted"),
            ("ویرایش","edit","رکورد DNS ویرایش شد","DNS record edited"),
            ("افزودن گروهی","Bulk addition","افزودن گروهی رکوردها","DNS records added in bulk"),
            ("پاک کردن کش","Purge cache","کش آدرس پاک شد","URL cache purged"),
            ("پاک کردن تمام کش","Purge all cache","تمام کش پاک شد","All cache purged"),
            ("پروکسی روشن","Enable proxy","پروکسی فعال شد","Proxy enabled"),
            ("پروکسی خاموش، IP مبدأ آشکار می‌شود","Disable proxy. This exposes the origin IP.",
             "پروکسی غیرفعال شد","Proxy disabled"),
            ("بازیابی کامل DNS • رکوردهای جدیدتر ممکن است حذف شوند",
             "Full DNS restore • Newer records may be deleted","DNS بازیابی شد","DNS restored"),
        ):
            if action in (fa,en):
                return prefix+domain+" • "+self.tr(label_fa,label_en)
        return line

    def log(self, message):
        if self.state:
            file = self.state/"history"
            lines = file.read_text(encoding="utf8").splitlines() if file.exists() else []
            lines.append(time.strftime("%m-%d %H:%M",time.gmtime())+" • "+self.account+" • "+message)
            atomic_write(file,"\n".join(lines[-100:]))

    def history(self):
        file = self.state/"history"
        lines = file.read_text(encoding="utf8").splitlines() if file.exists() else []
        recent = [self.format_activity(line) for line in reversed(lines[-15:])]
        self.screen(self.tr("آخرین تغییرات ربات • UTC\n", "Recent bot activity • UTC\n")+("\n".join(recent) or self.tr("هنوز تغییری ثبت نشده.", "No changes recorded yet.")))

    def snapshot(self,base,name,records):
        if not self.state:
            raise Problem(self.tr("فضای بکاپ فعال نیست.", "Backup storage is unavailable."))
        folder = self.state/base[1:]
        folder.mkdir(exist_ok=True)
        file = folder/(str(time.time_ns())+".json")
        atomic_write(file,dump(dict(domain=name,records=records)))
        for stale in sorted(folder.glob("*.json"))[:-20]:
            stale.unlink()

    def backups(self):
        def save():
            self.snapshot(self.base,self.domain,self.all_items(self.path))
            self.log(self.tr("بکاپ ", "Backup ")+self.domain)
            self.backups()
        buttons = [(self.tr("📥 ذخیره نسخه جدید", "📥 Save snapshot"),save)]
        for file in sorted((self.state/self.base[1:]).glob("*.json"),reverse=True):
            buttons.append((time.strftime("%Y-%m-%d  %H:%M:%S",time.gmtime(file.stat().st_mtime)),partial(self.restore,file)))
        self.screen(self.tr(f"{self.domain}\n۲۰ نسخه آخر DNS • UTC\nبرای دیدن تفاوت‌ها یک نسخه را انتخاب کنید.", f"{self.domain}\nLast 20 DNS snapshots • UTC\nSelect one to review changes."),buttons+[(self.tr("بازگشت", "Back"),self.details)])

    def restore(self,file):
        data = json.loads(file.read_text())
        if data["domain"] != self.domain:
            raise Problem(self.tr("دامنه متفاوت است.", "The domain does not match."))
        now = self.all_items(self.path)
        before = {r["id"]:r for r in data["records"]}
        current = {r["id"]:r for r in now}
        batch = {"deletes":[],"posts":[],"puts":[]}
        for rid,r in current.items():
            if rid not in before:
                batch["deletes"].append({"id":rid})
        for rid,r in before.items():
            fields = {k:r[k] for k in FIELDS if k in r}
            if rid not in current:
                batch["posts"].append(fields)
            elif any(current[rid].get(k)!=r.get(k) for k in FIELDS):
                batch["puts"].append(dict(fields,id=rid))
        self.plan([(self.base,self.domain,now,batch)],self.tr("بازیابی کامل DNS • رکوردهای جدیدتر ممکن است حذف شوند", "Full DNS restore • Newer records may be deleted"),self.backups)

    def bulk(self):
        def prompt():
            self.screen(self.tr("آی‌پی قبلی و جدید را با فاصله بفرستید.\n192.0.2.1 192.0.2.2", "Send the old and new IP addresses separated by a space.\n192.0.2.1 192.0.2.2"),
                        [(self.tr("لغو", "Cancel"),self.bulk)],self.swap)
        self.screen(self.tr(f"عملیات گروهی • {self.account}\nهمه دامنه‌های این حساب بررسی می‌شوند. تغییر پس از پیش‌نمایش است.", f"Bulk changes • {self.account}\nAll domains in this account will be checked. Review the preview before applying changes."),
                    [(self.tr("تغییر IP", "Replace IP"),prompt),(self.tr("🟠 روشن کردن پروکسی", "🟠 Enable proxy"),partial(self.scan,True)),
                     (self.tr("⚪ خاموش کردن پروکسی", "⚪ Disable proxy"),partial(self.scan,False)),(self.tr("بازگشت", "Back"),partial(self.zones,self.account))])

    def swap(self,text):
        import ipaddress
        old,new = map(ipaddress.ip_address,text.split())
        if old.version != new.version or old==new:
            raise Problem(self.tr("دو IP متفاوت از یک نسخه وارد کنید.", "Enter two different addresses of the same IP version."))
        self.scan(None,str(old),str(new))

    def scan(self,proxy,old=None,new=None):
        plans = []
        zones = self.all_items()
        def fetch(zone):
            return self.all_items("/"+zone["id"]+"/dns_records")
        for z,records in zip(zones,read_many(fetch,zones)):
            base = "/"+z["id"]
            changes = []
            for r in records:
                if proxy is None:
                    if r["type"] in ("A","AAAA") and r["content"]==old:
                        changes.append(dict(id=r["id"],content=new))
                elif r.get("proxiable") and r.get("proxied")!=proxy:
                    changes.append(dict(id=r["id"],proxied=proxy,ttl=1))
            if changes:
                plans.append((base,z["name"],records,{"patches":changes}))
        self.plan(plans, f"{old} → {new}" if old else (self.tr("پروکسی روشن", "Enable proxy") if proxy else self.tr("پروکسی خاموش، IP مبدأ آشکار می‌شود", "Disable proxy. This exposes the origin IP.")),self.bulk)

    def multi(self):
        def parse(text):
            rows = json.loads(text)
            if not isinstance(rows,list) or not rows:
                raise ValueError
            for r in rows:
                if not isinstance(r,dict) or set(r)-set(FIELDS) or not r.get("type"):
                    raise ValueError
                label = r["name"].lower().rstrip(".")
                if label=="@":
                    label = self.domain
                if not ("."+label).endswith("."+self.domain):
                    label += "."+self.domain
                r["name"] = label
            self.plan([(self.base,self.domain,self.all_items(self.path),{"posts":rows})],self.tr("افزودن گروهی", "Bulk addition"),self.records)
        self.screen(self.tr('فهرست JSON بفرستید. نمونه قابل استفاده برای هر دامنه\n[{"type":"A","name":"@","content":"192.0.2.1"},{"type":"CNAME","name":"www","content":"example.org"}]', "Send a JSON array. Example:\n[{\"type\":\"A\",\"name\":\"@\",\"content\":\"192.0.2.1\"},{\"type\":\"CNAME\",\"name\":\"www\",\"content\":\"example.org\"}]"),
                    [(self.tr("بازگشت", "Back"),self.records)],parse)

    def plan(self,plans,title,back):
        lines = []
        for base,name,records,batch in plans:
            byid = {r["id"]:r for r in records}
            for kind,changes in batch.items():
                for change in changes:
                    old = byid.get(change.get("id"),{})
                    before = {k:old[k] for k in FIELDS if k in old}
                    after = {k:v for k,v in change.items() if k!="id"}
                    lines.append(f"{name} • {kind}\n"+json.dumps(before,ensure_ascii=False)+" → "+json.dumps(after,ensure_ascii=False))
        if not lines:
            return self.screen(self.tr("تغییری لازم نیست.", "No changes needed."),[(self.tr("بازگشت", "Back"),back)])
        if sum(map(len,lines))>18000:
            raise Problem(self.tr("پیش‌نمایش بسیار بزرگ است. تغییرات را در گروه‌های کوچک‌تر انجام دهید.", "Preview too large. Split changes into smaller groups."))
        def apply():
            done = []
            for base,name,records,batch in plans:
                path = base+"/dns_records"
                try:
                    current = self.all_items(path)
                    if {r["id"]:r for r in current}!={r["id"]:r for r in records}:
                        raise Problem(self.tr("رکوردها تغییر کرده‌اند. دوباره بررسی کنید.", "Records changed. Review them again."))
                    self.snapshot(base,name,current)
                    self.cf(path+"/batch","POST",{k:v for k,v in batch.items() if v})
                    done.append(name)
                    self.log(name+" "+title)
                except Exception as exc:
                    reason = str(exc) if isinstance(exc,Problem) else self.tr("وضعیت آخرین درخواست را بررسی کنید.", "Check the result of the last request.")
                    return self.screen(self.tr("توقف در ", "Stopped at ")+name+"\n"+reason+self.tr("\nموفق: ", "\nSucceeded: ")+(", ".join(done) or self.tr("هیچ", "None")),[(self.tr("بازگشت", "Back"),back)])
            self.screen(self.tr("✅ انجام شد\n", "✅ Done\n")+"\n".join(done),[(self.tr("بازگشت", "Back"),back)])
        self.screen(self.tr(f"{self.account} • {title}\n{len(lines)} تغییر\n", f"{self.account} • {title}\nChanges: {len(lines)}\n")+"\n\n".join(lines),
                    [(self.tr("تأیید تغییرات", "Confirm changes"),apply),(self.tr("لغو", "Cancel"),back)])

    def purge(self):
        self.confirm(self.base + "/purge_cache", "POST", {"purge_everything": True},
                     self.tr("پاک کردن تمام کش", "Purge all cache"), self.details)

    def records(self, page=1, query=""):
        data = self.cf(self.path, page=page, per_page=10, **({"search": query} if query else {}))
        self.back = partial(self.records, page, query)
        actions = [(self.tr("➕ رکورد جدید", "➕ New record"), self.create), (self.tr("🔎 جستجو", "🔎 Search"), self.search), (self.tr("➕ افزودن گروهی", "➕ Add multiple"),self.multi)]
        for r in data["result"]:
            label = f"{r['type']} {r['name']} • {r.get('content','')}"
            actions.append((label, partial(self.record, r["id"])))
        self.pages(actions, data, page, partial(self.records, query=query))
        actions.append((self.tr("مشخصات دامنه", "Domain details"), self.details))
        self.screen(self.tr(f"{self.domain} | DNS | صفحه {page}\n{query}", f"{self.domain} | DNS | Page {page}\n{query}"), actions)

    def search(self):
        self.screen(self.tr("نام یا مقدار رکورد را بفرستید", "Send a record name or value."), [(self.tr("لغو", "Cancel"), self.back)],
                    lambda q: self.records(1, q))

    def create(self):
        types = {"A":"IPv4", "AAAA":"IPv6", "CNAME":self.tr("نام مستعار", "Alias"),
                 "TXT":self.tr("متن", "Text"), "MX":self.tr("ایمیل", "Mail"), "NS":self.tr("نیم‌سرور", "Nameserver")}
        options = [(f"{kind} • {label}", partial(self.new_name, kind))
                   for kind,label in types.items()]
        self.screen(self.tr(f"➕ {self.domain}\nنوع رکورد را انتخاب کنید.\nبرای اتصال به IPv4 گزینه A را بزنید.", f"➕ {self.domain}\nSelect a record type.\nChoose A for IPv4."),
                    options+[(self.tr("⚡ ورود سریع / JSON", "⚡ Quick add / JSON"), self.quick_create), (self.tr("لغو", "Cancel"), self.back)], self.parse)

    def new_name(self, kind, error=""):
        def receive(name):
            name = (name[:-1] if name.endswith(".") else name).lower()
            if name == "@":
                name = self.domain
            elif name != self.domain and not name.endswith("." + self.domain):
                name += "." + self.domain
            if len(name)>253 or not re.fullmatch(r"(?:\*\.)?[\w-]{1,63}(?:\.[\w-]{1,63})*", name, re.ASCII):
                return self.new_name(kind,self.tr("نام معتبر نیست. فقط نام را بدون لینک بفرستید.\n", "Invalid name. Send a name without a URL.\n"))
            self.new_value(kind,name)
        choices = [(self.tr("دامنه اصلی @", "Root domain @"),partial(receive,"@")), ("www",partial(receive,"www")),
                   (self.tr("‹ تغییر نوع", "‹ Change type"), self.create), (self.tr("لغو", "Cancel"),self.back)]
        self.screen(self.tr(f"{error}{kind} • {self.domain}\nنام را انتخاب کنید یا زیر‌دامنه‌ای مثل api را بفرستید.", f"{error}{kind} • {self.domain}\nChoose a name or send a subdomain such as api."),
                    choices,receive)

    def new_value(self, kind, name, error=""):
        import ipaddress
        hints = {"A":self.tr("آدرس IPv4 سرور را بفرستید.\n192.0.2.1", "Send the server IPv4 address.\n192.0.2.1"),
                 "AAAA":self.tr("آدرس IPv6 سرور را بفرستید.\n2001:db8::1", "Send the server IPv6 address.\n2001:db8::1"),
                 "CNAME":self.tr("نام کامل مقصد را بفرستید.\ntarget.example.org", "Send the full target hostname.\ntarget.example.org"),
                 "TXT":self.tr("متن رکورد را بفرستید.", "Send the record text."),
                 "MX":self.tr("نام کامل سرور ایمیل را بفرستید.\nmail.example.org", "Send the full mail server hostname.\nmail.example.org"),
                 "NS":self.tr("نام کامل نیم‌سرور را بفرستید.\nns1.example.org", "Send the full nameserver hostname.\nns1.example.org")}
        def receive(value):
            try:
                if kind in ("A","AAAA"):
                    address = ipaddress.IPv4Address if kind=="A" else ipaddress.IPv6Address
                    if "%" in value:
                        raise ValueError
                    value = str(address(value))
                elif kind != "TXT":
                    value = value.lower()
                    if value.endswith("."):
                        value = value[:-1]
                    if (len(value)>253 or "." not in value or value.split(".")[-1].isdigit()
                            or any(not re.fullmatch(r"[a-z0-9_](?:[a-z0-9_-]{0,61}[a-z0-9_])?", part)
                                   for part in value.split("."))
                            or (kind=="CNAME" and name==value)):
                        raise ValueError
            except ValueError:
                return self.new_value(kind,name,self.tr("مقدار معتبر نیست. دوباره امتحان کنید.\n", "Invalid value. Please try again.\n"))
            body = dict(type=kind,name=name,content=value,ttl=1)
            if kind=="MX":
                return self.new_priority(body)
            if kind in ("A","AAAA","CNAME"):
                body["proxied"] = False
            self.new_review(body)
        choices = []
        if kind=="CNAME" and name!=self.domain:
            choices.append((self.tr("مقصد دامنه اصلی", "Use root domain"),partial(receive,self.domain)))
        self.screen(f"{error}{kind} • {name}\n{hints[kind]}",
                    choices+[(self.tr("‹ تغییر نام", "‹ Change name"),partial(self.new_name,kind)),(self.tr("لغو", "Cancel"),self.back)],receive)

    def new_priority(self, body):
        def receive(text):
            if not text.isdecimal() or not 0 <= int(text) <= 65535:
                return self.new_priority(body)
            self.new_review(dict(body,priority=int(text)))
        self.screen(self.tr("اولویت MX را انتخاب کنید یا عددی بین ۰ تا ۶۵۵۳۵ بفرستید.", "Choose an MX priority or enter a number from 0 to 65535."),
                    [("10",partial(receive,"10")),("20",partial(receive,"20")),
                     (self.tr("‹ تغییر مقصد", "‹ Change target"),partial(self.new_value,"MX",body["name"]))],receive)

    def new_review(self, body):
        kind, name = body["type"], body["name"]
        preview = self.tr(f"حساب • {self.account}\nنوع • {kind}\nنام • {name}\nمقدار • {body['content']}\nTTL • خودکار", f"Account • {self.account}\nType • {kind}\nName • {name}\nValue • {body['content']}\nTTL • Auto")
        choices = []
        if "proxied" in body:
            on = body["proxied"]
            preview += self.tr("\nپروکسی • ", "\nProxy • ") + (self.tr("🟠 روشن", "🟠 On") if on else self.tr("⚪ خاموش (DNS only)", "⚪ Off (DNS only)"))
            choices.append((self.tr("خاموش کردن پروکسی", "Disable proxy") if on else self.tr("🟠 روشن کردن پروکسی", "🟠 Enable proxy"),
                            partial(self.new_review,dict(body,proxied=not on))))
        if "priority" in body:
            preview += self.tr(f"\nاولویت • {body['priority']}", f"\nPriority • {body['priority']}")
            choices.append((self.tr("تغییر اولویت", "Change priority"),partial(self.new_priority,body)))
        choices.extend([(self.tr("تغییر مقدار", "Change value"),partial(self.new_value,kind,name)),
                        (self.tr("تغییر نام", "Change name"),partial(self.new_name,kind))])
        self.confirm(self.path,"POST",body,self.tr("افزودن", "add"),self.records,summary=preview,options=choices)

    def quick_create(self):
        self.screen(self.tr('نوع، نام و مقدار را با فاصله بفرستید یا JSON کامل وارد کنید.\n'
                    'A www 192.0.2.1\nMX @ mail.example.org 10\n'
                    '{"type":"A","name":"@","content":"192.0.2.1","ttl":1,"proxied":true}', "Send type, name and value separated by spaces, or a full JSON object.\nA www 192.0.2.1\nMX @ mail.example.org 10\n{\"type\":\"A\",\"name\":\"@\",\"content\":\"192.0.2.1\",\"ttl\":1,\"proxied\":true}"),
                    [(self.tr("لغو", "Cancel"), self.back)], self.parse)

    def parse(self, text, old=None):
        if text.startswith("{"):
            body = json.loads(text)
        elif old:
            raise ValueError
        else:
            kind, name, value = text.split(maxsplit=2)
            body = dict(type=kind.upper(), name=name, content=value, ttl=1)
            if body["type"] == "MX":
                body["content"], priority = value.rsplit(None, 1)
                body["priority"] = int(priority)
        if not body or set(body).difference(FIELDS):
            raise ValueError
        if "name" in body:
            name = body["name"].rstrip(".").lower()
            if not name:
                raise ValueError
            if name == "@":
                name = self.domain
            elif name != self.domain and not name.endswith("." + self.domain):
                name += "." + self.domain
            body["name"] = name
        if old:
            self.edit(old, body)
        else:
            self.confirm(self.path, "POST", body, self.tr("افزودن", "add"), self.records)

    def record(self, rid):
        r = self.cf(self.path + "/" + rid)["result"]
        actions = []
        for field in ("name", "content", "ttl", "priority", "comment"):
            if field == "priority" and field not in r:
                continue
            actions.append((self.tr("تغییر ", "Edit ") + field, partial(self.field, r, field)))
        if r.get("proxiable"):
            actions.append((self.tr("خاموش کردن پروکسی", "Disable proxy") if r.get("proxied") else self.tr("روشن کردن پروکسی", "Enable proxy"),
                            partial(self.edit, r, {"proxied": not r.get("proxied"), "ttl": 1})))
        actions.extend([(self.tr("ویرایش پیشرفته JSON", "Advanced JSON edit"), partial(self.advanced, r)),
                        (self.tr("حذف رکورد", "Delete record"), partial(self.edit, r, None)), (self.tr("بازگشت", "Back"), self.back)])
        self.screen(dump({k: r[k] for k in FIELDS if k in r}), actions)

    def field(self, r, key):
        def receive(value):
            if key in ("ttl", "priority"):
                value = int(value)
            self.parse(dump({key: value}), r)
        self.screen(self.tr(f"مقدار جدید {key} را بفرستید. TTL خودکار برابر 1 است.", f"Send the new {key} value. Use 1 for automatic TTL."),
                    [(self.tr("لغو", "Cancel"), self.back)], receive)

    def advanced(self, r):
        self.screen(self.tr('فقط فیلدهای تغییرکرده را بفرستید.\n{"ttl":300,"proxied":false}', "Send only the fields to change.\n{\"ttl\":300,\"proxied\":false}"),
                    [(self.tr("لغو", "Cancel"), self.back)], lambda text: self.parse(text, r))

    def edit(self, old, body):
        method = "DELETE" if body is None else "PATCH"
        self.confirm(self.path + "/" + old["id"], method, body,
                     self.tr("حذف", "delete") if body is None else self.tr("ویرایش", "edit"), self.back, old)

    def confirm(self, path, method, body, title, back, old=None, summary=None, options=()):
        def apply():
            if old and self.cf(path)["result"] != old:
                raise Problem(self.tr("رکورد تغییر کرده است. دوباره بررسی کنید.", "The record has changed. Check it again."))
            if self.state and "/dns_records" in path:
                records = self.all_items(self.path)
                if old and old not in records:
                    raise Problem(self.tr("رکورد تغییر کرده است.", "The record has changed."))
                self.snapshot(self.base,self.domain,records)
            try:
                self.cf(path, method, body)
            except Problem as exc:
                if path.endswith("/purge_cache"):
                    raise Problem(self.tr(f"{exc}\nدر صورت خطای دسترسی، مجوز Cache Purge را بررسی کنید.", f"{exc}\nFor permission errors, check Cache Purge access.")) from exc
                raise
            self.log(self.domain+" "+title)
            self.screen(self.tr("✅ انجام شد", "✅ Done"), [(self.tr("بازگشت", "Back"), back)])
        preview = f"{self.account} | {self.domain}\n{title}\n"
        if old:
            preview += dump({k: old[k] for k in FIELDS if k in old}) + "\n"
        if body:
            preview += dump(body)
        self.screen(summary or preview, [(self.tr("تأیید ", "Confirm ") + title, apply), (self.tr("لغو", "Cancel"), back), *options])

    def check_admin(self):
        chat = self.tg("getChat", chat_id=self.admin)
        if chat.get("type") != "private" or chat.get("id") != self.admin:
            raise Problem("Expected the configured private admin chat")

    def wait_for_telegram(self):
        delay = 5
        while True:
            stage = "Check BOT_TOKEN [5] and Telegram connectivity"
            try:
                service_status("Checking Telegram bot token")
                if not self.tg("getMe").get("is_bot"):
                    raise Problem("Invalid bot")
                stage = "Check ADMIN_CHAT_ID [5] and send /start privately to this bot"
                service_status("Checking private admin chat")
                self.check_admin()
                stage = "Check webhook, duplicate polling sessions and network"
                service_status("Checking Telegram polling")
                updates = self.tg("getUpdates", offset=0, timeout=0,
                                  allowed_updates=["message", "callback_query"])
                if not isinstance(updates, list):
                    raise Problem("Unexpected polling response")
            except (Problem, OSError, ValueError) as error:
                wait = max(delay, getattr(error, "retry_after", 0))
                reason = f"{stage}. Retrying in {wait}s."
                service_status(reason)
                print(reason, flush=True)
                time.sleep(wait)
                delay = min(delay*2, 60)
                continue
            service_status("Telegram ready", ready=True)
            return updates

    def run(self):
        initial = self.wait_for_telegram()
        next_check = 0
        offset = 0
        delay = 1
        while True:
            try:
                if self.state and time.monotonic() >= next_check:
                    next_check = time.monotonic() + 900
                    try:
                        self.notify()
                    except Exception as exc:
                        print("Monitor:",type(exc).__name__,flush=True)
                if initial is not None:
                    updates, initial = initial, None
                else:
                    updates = self.tg("getUpdates", offset=offset, timeout=25,
                                      allowed_updates=["message", "callback_query"])
                delay = 1
                for update in updates:
                    offset = update["update_id"] + 1
                    try:
                        self.handle(update)
                    except Problem as error:
                        if error.retry_after:
                            raise
                        self.screen(self.tr("خطای API\n", "API error\n") + str(error))
                    except (ValueError, TypeError, AttributeError):
                        self.screen(self.tr("قالب ورودی معتبر نیست. /start", "Invalid input. Use /start to try again."))
                    except Exception as error:
                        print(type(error).__name__, flush=True)
                        self.screen(self.tr("نتیجه نامشخص است. قبل از تکرار، وضعیت را بررسی کنید.", "Result unknown. Check the current state before retrying."))
            except Exception as error:
                wait = max(delay, getattr(error,"retry_after",0))
                print("Polling:", type(error).__name__, "wait", wait, flush=True)
                time.sleep(wait)
                delay = min(delay*2,30)


def start(path):
    try:
        config = read_env(path.read_text(encoding="utf8"))
        if not config.get("admin") or not config.get("token"):
            raise ValueError
    except (OSError, ValueError):
        # systemd credentials are a snapshot. A restart picks up edits.
        reason = "Invalid Telegram configuration. Edit .env [5] and restart [3]."
        service_status(reason)
        print(reason, flush=True)
        while True:
            time.sleep(3600)
    Bot(config).run()


if __name__ == "__main__":
    start(Path(os.environ["CREDENTIALS_DIRECTORY"]) / "config")
