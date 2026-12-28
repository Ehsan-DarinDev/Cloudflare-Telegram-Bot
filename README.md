# Cloudflare Telegram Bot

**فارسی** · [English](#english) · [GitHub Actions](https://github.com/Ehsan-DarinDev/Cloudflare-Telegram-Bot/actions/workflows/tests.yml)

مدیریت دامنه‌ها و DNS چند حساب کلودفلر در چت خصوصی تلگرام، به فارسی و انگلیسی.

[نصب](#install-fa) · [شروع کار](#setup-fa) · [کنترل سرور](#cli-fa) · [رفع مشکل](#help-fa)

<a id="install-fa"></a>
## نصب روی لینوکس

برای Ubuntu 22.04+ یا Debian 12+ با Python 3.10+، سیستم‌دی ۲۴۷ یا بالاتر و دسترسی `sudo`. نصب‌کننده در صورت نیاز Python، Git، Nano و گواهی‌های CA را با apt نصب می‌کند. ربات از طریق polling با تلگرام ارتباط می‌گیرد و به باز کردن پورت ورودی یا نصب بسته‌های pip نیاز ندارد.

این دستور [کد شاخهٔ اصلی](https://github.com/Ehsan-DarinDev/Cloudflare-Telegram-Bot/tree/main) را با دسترسی ریشه اجرا می‌کند. قبل از اجرا، منبع و [نصب‌کننده](install.sh) را بررسی کنید.

```sh
sudo sh -ec 'r=Ehsan-DarinDev/Cloudflare-Telegram-Bot; command -v git >/dev/null || { apt-get update && apt-get install -y git ca-certificates; }; d=$(mktemp -d); git clone --depth 1 -b main "https://github.com/$r.git" "$d"; sh "$d/install.sh" "$r"'
```

اگر پروژه را قبلاً دریافت کرده‌اید، از پوشهٔ پروژه `sudo sh install.sh` را اجرا کنید. برای استقرار از ویندوز، ابتدا کلید میزبان SSH را تأیید کنید و سپس در PowerShell دستور `./deploy.ps1 -Server root@your-server.example` را با نشانی سرور خود اجرا کنید.

<a id="setup-fa"></a>
## راه‌اندازی اولیه

1. در [BotFather](https://t.me/BotFather) یک ربات اختصاصی بسازید. webhook و هر برنامهٔ دیگری را که پیام‌های همین ربات را دریافت می‌کند غیرفعال کنید. در چت خصوصی ربات `/start` بفرستید.
2. روی سرور `sudo cfbot` را اجرا کنید. با گزینهٔ **۵** فایل تنظیمات را باز کنید. در `BOT_TOKEN` توکن ربات و در `ADMIN_CHAT_ID` شناسهٔ عددی مثبت چت خصوصی مدیر را بدون گیومه بگذارید. در Nano با Ctrl+O و Enter ذخیره کنید و با Ctrl+X خارج شوید. [نمونهٔ تنظیمات](.env.example)
3. با گزینهٔ **۶** برای هر حساب یک نام و [توکن API کلودفلر](https://dash.cloudflare.com/profile/api-tokens) وارد کنید. برای تعویض توکن، همان نام حساب را وارد کنید. **توکن هنگام تایپ روی صفحه دیده می‌شود.** آن را در تلگرام، گزارش خطا یا مخزن قرار ندهید.
4. هنگام تنظیم اولیه، بعد از ذخیره `n` بزنید تا ابتدا با گزینهٔ **۸** اتصال را بررسی کنید. سپس با **۱** ربات را روشن کنید. در تلگرام دوباره `/start` بفرستید.

شناسهٔ مدیر را شخصاً بازبینی کنید. اگر ربات به چت خصوصی معتبر دیگری دسترسی داشته باشد، نمی‌تواند تشخیص دهد آن شخص مدیر مورد نظر شما نیست.

### دسترسی‌های کلودفلر

توکن را به دامنه‌های مورد نیاز محدود کنید. برای هر قابلیت فقط مجوز مربوط به آن را اضافه کنید. [راهنمای مجوزها](https://developers.cloudflare.com/fundamentals/api/reference/permissions/)

| کاربرد | مجوز |
|---|---|
| فهرست دامنه‌ها و مدیریت DNS | Zone Read + DNS Edit |
| افزودن یا حذف دامنه | Zone Edit با محدودهٔ مناسب؛ حذف به دسترسی خواندن DNS برای بکاپ هم نیاز دارد |
| SSL، امنیت و حالت توسعه | Zone Settings Edit |
| پاک کردن کش | Cache Purge |
| گزارش روز گذشته | Analytics Read |

## کار با ربات

با `/language` یا دکمهٔ **🌐 فارسی / English** زبان را تغییر دهید. پیش‌فرض فارسی است و انتخاب شما پس از ریستارت و آپدیت حفظ می‌شود. فقط دکمه‌های آخرین منو تا پنج دقیقه فعال‌اند. برای شروع دوباره `/start` بفرستید.

| مسیر | کارهایی که می‌توانید انجام دهید |
|---|---|
| خانه | جستجوی دامنه میان حساب‌ها، بررسی وضعیت حساب‌ها و مشاهدهٔ تاریخچه |
| حساب ← دامنه‌ها | افزودن دامنه، دیدن نیم‌سرورها و وضعیت فعال‌سازی |
| دامنه ← رکوردهای DNS | جستجو، افزودن مرحله‌ای، ویرایش، حذف، تنظیم TTL و پروکسی |
| حساب ← تغییر گروهی | جایگزینی IP در رکوردهای A یا AAAA و تغییر پروکسی رکوردهای پشتیبانی‌شده |
| دامنه ← امنیت و SSL | حالت SSL، اجبار HTTPS و سطح امنیت از جمله Under Attack |
| دامنه ← کش و توسعه | پاک کردن کش یک URL یا کل دامنه و تغییر Development Mode |
| دامنه ← گزارش دیروز | درخواست‌ها، درخواست‌های کش‌شده، ترافیک و تهدیدهای روز قبل به وقت UTC، در صورت وجود داده |

### اولین رکورد DNS

در **رکوردهای DNS ← رکورد جدید** یکی از انواع `A`، `AAAA`، `CNAME`، `TXT`، `MX` یا `NS` را انتخاب کنید. برای دامنهٔ اصلی `@` و برای زیردامنه نام کوتاه مثل `www` را بفرستید. در پیش‌نمایش، نام کامل، مقدار و وضعیت پروکسی را بررسی کنید.

برای ورود سریع، یک سطر از نمونه‌های زیر را با مقادیر واقعی خودتان بفرستید. افزودن گروهی هم فهرست JSON می‌پذیرد.

```text
A www 192.0.2.10
MX @ mail.example.org 10
```

### بکاپ، تاریخچه و اعلان‌ها

- ربات پیش از تغییر DNS بکاپ می‌گیرد. در منوی دامنه می‌توانید دستی هم بکاپ بگیرید. تا **۲۰ نسخه برای هر دامنه** نگهداری می‌شود. پیش از بازیابی، تفاوت‌ها را مرور کنید. بازیابی کامل ممکن است رکوردهای جدیدتر را حذف کند.
- تغییر گروهی روی دامنه‌های حساب انتخابی اجرا می‌شود. اگر عملیات در یک دامنه متوقف شود، تغییرات دامنه‌های قبلی ممکن است اعمال شده باشند. قبل از تکرار، نتیجه را بررسی کنید.
- حذف دامنه به تایپ نام کامل، تأیید نهایی و بکاپ موفق DNS نیاز دارد. این کار ممکن است سایت و ایمیل را قطع کند. بکاپ DNS تنظیمات SSL یا کل دامنه را برنمی‌گرداند. افزودن دامنه هم به معنی خرید آن نیست.
- **تاریخچه** ۱۵ فعالیت آخر ربات را به وقت UTC نشان می‌دهد.
- **اعلان‌ها** به‌صورت پیش‌فرض خاموش است. پس از فعال‌سازی، ربات تقریباً هر ۱۵ دقیقه وضعیت دامنه در کلودفلر را بررسی می‌کند و تغییرات و خلاصهٔ روزانه را می‌فرستد. دسترسی واقعی سایت و انقضای گواهی را آزمایش نمی‌کند.

<a id="cli-fa"></a>
## منوی سرور و آپدیت

با `sudo cfbot` وارد شوید. **Ctrl+C** در منوی اصلی فقط از برنامهٔ مدیریت خارج می‌شود و سرویس ربات به کار ادامه می‌دهد.

| گزینه | عملکرد |
|---|---|
| ۱ / ۲ / ۳ / ۴ | شروع، توقف، ریستارت و وضعیت سرویس |
| ۵ / ۶ / ۷ | ویرایش فایل تنظیمات، ثبت یا تغییر حساب، حذف حساب از تنظیمات محلی |
| ۸ / ۹ | بررسی تلگرام و فهرست دامنه‌های حساب‌ها، مشاهدهٔ لاگ زنده |
| ۱۰ | حذف برنامه، سرویس و توکن‌های محلی پس از تایپ `DELETE` |
| ۱۱ / ۰ | آپدیت از گیت‌هاب، خروج از منو |

**بعد از ذخیره در گزینهٔ ۵ یا ۶**، پاسخ `y` تنظیمات کامل را با ریستارت اعمال می‌کند و حتی ربات متوقف را روشن می‌کند. با `n` تغییرات ذخیره می‌شوند و تا شروع یا ریستارت بعدی، تنظیمات در حال اجرا تغییر نمی‌کنند.

**برای آپدیت** گزینهٔ ۱۱ را بزنید. منبع باید `Ehsan-DarinDev/Cloudflare-Telegram-Bot` باشد. نصب محلی ممکن است بار اول نام مخزن را بخواهد. اگر مسیر قدیمی است، فایل `/etc/cftelegram/github` را اصلاح کنید. پس از بررسی نسخه و شناسهٔ کامیت، `y` برای نصب یا `n` برای لغو بزنید. نصب‌کننده تست‌ها را اجرا می‌کند، ربات تنظیم‌شده را حتی اگر متوقف بوده باشد ریستارت می‌کند و منوی جدید باز می‌شود.

**نگهداری داده‌ها** — فایل محرمانهٔ `/etc/cftelegram/.env` و داده‌های `/var/lib/cftelegram` هنگام آپدیت حفظ می‌شوند. از هر دو مسیر بکاپ امن بگیرید. گزینهٔ ۱۰ فایل تنظیمات را حذف می‌کند اما بکاپ‌ها و تاریخچه روی سرور می‌مانند. این گزینه DNS کلودفلر را تغییر نمی‌دهد.

<a id="help-fa"></a>
## رفع مشکل

| نشانه | اقدام |
|---|---|
| `activating` | Enter را برای تازه‌سازی بزنید. گزینهٔ ۴ مرحلهٔ انتظار و گزینهٔ ۹ لاگ را نشان می‌دهد. توکن، چت خصوصی و اولین درخواست دریافت پیام باید تأیید شوند. |
| خطای چت مدیر | در چت خصوصی ربات `/start` بفرستید. شناسه و توکن را با گزینهٔ ۵ اصلاح و با `y` ریستارت کنید. |
| خطای دریافت پیام | اتصال سرور به تلگرام، webhook و اجرای هم‌زمان ربات در جای دیگر را بررسی کنید. ربات دوباره تلاش می‌کند. |
| `running` ولی خطای کلودفلر | گزینهٔ ۸ را بزنید و مجوز و محدودهٔ توکن را بررسی کنید. خواندن دامنه‌ها به‌تنهایی مجوز نوشتن را تأیید نمی‌کند. |
| `stopped` | تنظیمات و حساب را با ۵ و ۶ کامل کنید، سپس گزینهٔ ۱ را بزنید. |

## English

[Install](#install) · [Telegram guide](#telegram-guide) · [Server menu](#server-menu) · [Troubleshooting](#troubleshooting)

One administrator can manage several Cloudflare accounts in a private Telegram chat. The bot uses long polling and needs no inbound port. The Telegram interface supports English and Persian. The Linux management menu is in English.

### Install

Use Ubuntu 22.04+ or Debian 12+ with systemd 247+, Python 3.10+ and sudo. The installer uses apt to install missing prerequisites including Python, Git, Nano and CA certificates. No pip dependencies are required.

Review [install.sh](install.sh) and the [main branch](https://github.com/Ehsan-DarinDev/Cloudflare-Telegram-Bot/tree/main) before running the following command as root.

```sh
sudo sh -ec 'r=Ehsan-DarinDev/Cloudflare-Telegram-Bot; command -v git >/dev/null || { apt-get update && apt-get install -y git ca-certificates; }; d=$(mktemp -d); git clone --depth 1 -b main "https://github.com/$r.git" "$d"; sh "$d/install.sh" "$r"'
```

From a local checkout, run `sudo sh install.sh`. To deploy from Windows, verify the SSH host key first, then run `./deploy.ps1 -Server root@your-server.example` in PowerShell with your own host.

### Configure

1. Create a dedicated bot with [BotFather](https://t.me/BotFather). Disable any webhook and stop other pollers for this bot. Send `/start` in your private chat with it.
2. Run `sudo cfbot` and choose **5**. Enter `BOT_TOKEN` and the positive numeric `ADMIN_CHAT_ID` without quotes. Save in Nano with Ctrl+O, Enter and Ctrl+X. See [.env.example](.env.example). Verify the ID yourself. Another accessible private chat can also pass Telegram validation.
3. Choose **6** and enter a label and a [Cloudflare API token](https://dash.cloudflare.com/profile/api-tokens). Repeat for each account or reuse a label to replace a token. **Token input is visible.** Keep tokens out of chats, issue reports and Git.
4. For first-time setup, answer **n** after saving so you can test with **8** before starting with **1**. Send `/start` again to open the bot.

Scope tokens to the zones you manage. Grant only the [permissions](https://developers.cloudflare.com/fundamentals/api/reference/permissions/) you need.

| Task | Permissions |
|---|---|
| List zones and manage DNS | Zone Read + DNS Edit |
| Add or remove zones | Zone Edit with suitable scope, plus DNS read access for the pre-removal snapshot |
| SSL, security and development mode | Zone Settings Edit |
| Purge cached content | Cache Purge |
| Yesterday’s analytics | Analytics Read |

### Telegram guide

Send `/language` or tap **🌐 فارسی / English** to switch from the Persian default. The selection survives restarts and upgrades. Use the latest menu within five minutes, or send `/start` for a fresh one.

| Menu | What you can do |
|---|---|
| Home | Search across accounts, review zone status and open activity history |
| Account | Add a domain, inspect nameservers and check activation |
| DNS records | Search, add, edit or delete records and adjust TTL or proxy settings |
| Bulk changes | Replace matching A or AAAA addresses, or toggle proxying on eligible records in one account |
| Security & SSL | Set SSL mode, Always Use HTTPS and security level, including Under Attack |
| Cache & dev mode | Purge one URL or the whole zone and toggle Development Mode |
| Yesterday | View requests, cache hits, traffic and threats for the previous UTC day when data is available |

**Add a record.** Open a domain, choose **DNS records → New record** and pick A, AAAA, CNAME, TXT, MX or NS. Use `@` for the root or a short name such as `www`. Review the full hostname, value and proxy state before confirming. For **Quick add**, send one example below with your own values. **Add multiple** accepts a JSON array.

```text
A www 192.0.2.10
MX @ mail.example.org 10
```

**Backups and changes.** The bot takes DNS snapshots before writes. You can also save a snapshot manually. Each zone retains up to 20 snapshots. Review the differences before restoring because newer records may be deleted. Bulk operations run zone by zone. If a later zone fails, earlier changes may already be live.

**Domain removal.** Type the full domain name and confirm again. Removal requires a successful DNS snapshot and may interrupt web and email service. A snapshot covers DNS records only. Adding a zone does not buy a domain.

**Activity and alerts.** History shows the last 15 bot actions in UTC. Optional alerts check Cloudflare zone status about every 15 minutes and send changes and daily summaries. They are off by default and do not test website uptime or certificate expiry.

### Server menu

Run `sudo cfbot`. Ctrl+C exits the management menu and leaves the bot service running.

| Option | Action |
|---|---|
| 1 / 2 / 3 / 4 | Start, stop, restart or inspect the service |
| 5 / 6 / 7 | Edit configuration, add or update an account, or remove a local account |
| 8 / 9 | Check Telegram and Cloudflare zone listing, or follow live logs |
| 10 | Type `DELETE` to uninstall the app, service and local credentials |
| 11 / 0 | Update from GitHub or exit |

After saving in **5** or **6**, choose **y** to restart now, including a stopped bot with complete settings. Choose **n** to save changes for the next start or restart.

**Update.** Choose **11**. Verify the source is `Ehsan-DarinDev/Cloudflare-Telegram-Bot`. Local installations may ask for the repository on first use. If the owner is outdated, correct `/etc/cftelegram/github` before updating. Review the version and commit, then enter **y** to install or **n** to cancel. The installer runs tests, restarts configured bots even if stopped and reopens the new menu.

**Data retention.** Updates preserve `/etc/cftelegram/.env` and `/var/lib/cftelegram`. Back up both securely. Uninstall removes local credentials but keeps snapshots and history on disk. Cloudflare DNS is unchanged.

### Troubleshooting

| Symptom | Next step |
|---|---|
| `activating` | Press Enter to refresh. Check **4** for the pending step and **9** for logs. The bot waits for token validation, a matching private chat and the first successful Telegram poll. |
| Admin chat error | Send `/start` privately. Correct the ID or token with **5** and restart with **y**. |
| Polling error | Check network access, webhooks and other pollers. The bot retries automatically. |
| `running` with Cloudflare errors | Use **8** and check token scope. A successful zone listing does not verify write access. |
| `stopped` | Complete **5** and **6**, then start with **1**. |

### Development

Run `python3 -m unittest -v` and `sh -n install.sh` from the project directory. [GitHub Actions](.github/workflows/tests.yml) runs tests on Python 3.10, 3.12 and 3.14 without production credentials.
