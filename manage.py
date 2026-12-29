#!/usr/bin/python3
import json
import os
from pathlib import Path
import shutil
import re
import subprocess
import sys
import tempfile

APP = Path("/opt/cftelegram")
SOURCE = Path("/etc/cftelegram/github")
sys.path.insert(0, str(APP))
from bot import CONFIG, Bot, Problem, read_env


def update():
    repo = SOURCE.read_text().strip() if SOURCE.exists() else input("Trusted GitHub owner/repo: ").strip()
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9-]{0,38}/[A-Za-z0-9_][A-Za-z0-9_.-]{0,99}",repo):
        print("Use owner/repo only.")
        pause_result()
        return
    url = "https://github.com/" + repo + ".git"
    print("Source:", url, "(main)")
    with tempfile.TemporaryDirectory() as tmp:
        target = Path(tmp)/"source"
        subprocess.run(["git","clone","--quiet","--depth=1","--single-branch","--branch","main",
                        url,str(target)],check=True,timeout=120,
                       env=dict(os.environ,GIT_TERMINAL_PROMPT="0"))
        revision = subprocess.check_output(["git","rev-parse","HEAD"],cwd=target,text=True).strip()
        version = (target/"VERSION").read_text().strip()
        if not re.fullmatch(r"\d+\.\d+\.\d+",version):
            raise ValueError("Invalid version")
        print("Version:",version,"Commit:",revision)
        while True:
            answer = input("Update now? [y/n]: ").strip().lower()
            if answer == "n":
                return False
            if answer == "y":
                break
        subprocess.run(["sh","install.sh",repo],cwd=target,check=True,
                       env=dict(os.environ, CFBOT_MENU_UPDATE="1"))
    return True


def service(action):
    cmd = ["systemctl", action, "cftelegram.service", "--no-pager"]
    if action in ("start", "restart", "try-restart"):
        cmd.append("--no-block")
    return subprocess.run(cmd).returncode


def render(config):
    rows = ["# Telegram | plain values, no quotes",
            "BOT_TOKEN=" + config.get("token", ""),
            "ADMIN_CHAT_ID=" + str(config.get("admin", "")),
            "", "# Cloudflare | use matching numbers for each pair",
            "# CF_NAME_1=main", "# CF_TOKEN_1=your_token"]
    for i, (name, token) in enumerate(config["accounts"].items(), 1):
        rows.extend(["", f"CF_NAME_{i}={name}", f"CF_TOKEN_{i}={token}"])
    return "\n".join(rows) + "\n"


def edit(config):
    original = CONFIG.read_text() if CONFIG.exists() else render(config)
    with tempfile.TemporaryDirectory(dir=CONFIG.parent) as tmp:
        draft = Path(tmp) / ".env"
        draft.write_text(original)
        while True:
            if subprocess.call(["nano", "-I", str(draft)]):
                return None
            text = draft.read_text()
            if text == original:
                return None
            try:
                new = read_env(text)
                if new.get("token") and (new["accounts"] or not config["accounts"]):
                    return new
            except ValueError:
                pass
            if input("Invalid settings or missing accounts. Reopen [y/N]? ") != "y":
                return None


def uninstall():
    print("Remove cfbot, service and ALL local tokens? Cloudflare DNS is unchanged.")
    if input("Type DELETE to uninstall: ") != "DELETE":
        return False
    subprocess.run(["systemctl", "disable", "--now", "cftelegram.service"], check=True)
    app = Path("/opt/cftelegram")
    for path in [Path("/etc/systemd/system/cftelegram.service"), app/"bot.py",
                 app/"README.md", app/"test_bot.py", app/"VERSION", SOURCE, CONFIG, CONFIG.with_name("settings.json"),
                 *(app/"__pycache__").glob("bot.*.pyc"), *(app/"__pycache__").glob("test_bot.*.pyc")]:
        path.unlink(missing_ok=True)
    for folder in (app/"__pycache__", app, CONFIG.parent):
        if folder.is_dir() and not any(folder.iterdir()):
            folder.rmdir()
    subprocess.run(["systemctl", "daemon-reload"], check=True)
    Path("/usr/local/sbin/cfbot").unlink()
    print("Uninstalled.")
    return True


def save(config):
    text = render(config)
    if read_env(text) != config:
        raise ValueError
    with tempfile.NamedTemporaryFile(mode="w", dir=CONFIG.parent, delete=False) as f:
        f.write(text)
    os.replace(f.name, CONFIG)


def interactive_screen():
    return sys.stdin.isatty() and sys.stdout.isatty()


def pause_result():
    if interactive_screen():
        input("\n  Press Enter to return to the menu...")


def menu(c):
    if interactive_screen():
        print("\033[2J\033[H", end="", flush=True)
    color = sys.stdout.isatty() and os.getenv("TERM") != "dumb" and "NO_COLOR" not in os.environ
    def paint(text, code="1;36"):
        return f"\033[{code}m{text}\033[0m" if color else text

    state = subprocess.run(["systemctl", "is-active", "cftelegram.service"],
                           capture_output=True, text=True).stdout.strip() or "unknown"

    running = state == "active"
    label = {"active":"running", "inactive":"stopped"}.get(state, state)
    print(paint("\n╔" + "═"*40 + "╗"))
    print(paint("║" + "Cloudflare DNS Manager Bot".center(40) + "║"))
    print(paint("╚" + "═"*40 + "╝"))
    color_code = "1;32" if running else ("1;33" if state=="activating" else "1;31")
    print("  Status:   " + paint("● " + label, color_code))
    if state=="activating":
        detail = subprocess.run(["systemctl","show","-p","StatusText","--value","cftelegram.service"],
                                capture_output=True,text=True).stdout.strip()
        print("  " + (detail or "Waiting for Telegram..."))
        print("  Enter: refresh    [4] Status    [5] Edit .env")
    if c.get("invalid"):
        print("  Invalid .env. Choose [5] to repair it.")
    print("  Version:  v" + (APP/"VERSION").read_text().strip())
    print("  Path:     /opt/cftelegram")
    print("  Accounts:", len(c["accounts"]), "\n")

    items = [
        ("🟢", "Start"), ("🔴", "Stop"), ("🔁", "Restart"),
        ("📊", "Status"), ("⚙️ ", "Edit .env"),
        ("🔑", "Add / edit account"), ("🗑️ ", "Remove account"),
        ("🔍", "Test API access"), ("📜", "Logs (live)"), ("🗑️ ", "Uninstall"), ("⬆️ ", "GitHub update"), ("🚪", "Exit")
    ]
    def cell(i):
        icon, title = items[i]
        return paint(f"{(i+1)%12:2})") + f" {icon} {title:<19}"

    if shutil.get_terminal_size().columns >= 55:
        for i in range(5):
            print(" " + cell(i) + "  " + cell(i+5).rstrip())
        print(" " + cell(10) + "  " + cell(11).rstrip())
    else:
        for i in range(12):
            print(" " + cell(i).rstrip())
    return input(paint("\n  Select an option: ")).strip()


def ask_yes_no(prompt):
    while True:
        answer = input(prompt).strip().lower()
        if answer in ("y", "n"):
            return answer == "y"
        print("Please enter y or n.")


def first_setup():
    if CONFIG.exists():
        print("Existing settings preserved. Use options 5 and 6 to edit them.")
        return
    print("\n  Cloudflare Telegram Bot | First setup")
    print("Send /start to your bot privately. Tokens are visible while typing.")
    while True:
        token = input("Telegram bot token: ").strip()
        if re.fullmatch(r"[0-9]+:[A-Za-z0-9_-]+", token):
            break
        print("Enter the token issued by BotFather.")
    while True:
        admin = input("Admin private chat ID: ").strip()
        if admin.isdecimal() and len(admin) <= 19 and int(admin) > 0:
            break
        print("Enter a positive numeric chat ID.")
    accounts = {}
    while True:
        name = input("Cloudflare account label (e.g. main): ").strip()
        if not name or len(name)>48 or not name.isprintable() or name in accounts:
            print("Enter a unique label of 1 to 48 characters.")
            continue
        while True:
            api = input("Cloudflare API token: ").strip()
            if api and api.isascii() and api.isprintable() and " " not in api:
                break
            print("Enter a token without spaces.")
        accounts[name] = api
        if not ask_yes_no("Add another Cloudflare account? [y/n]: "):
            break
    if CONFIG.exists():
        print("Settings were created by another session. No changes saved.")
        return
    save(dict(token=token, admin=int(admin), accounts=accounts))
    print("Settings saved. Use option 8 to check API access.")
    if ask_yes_no("Start bot now? [y/n]: "):
        if service("start"):
            print("Start failed. Check service status [4].")
        else:
            print("Start requested. Check readiness with option 4.")


def prompt_restart(config):
    print("Settings saved. Choose n to apply on the next start or restart.")
    if not ask_yes_no("Restart bot now? [y/n]: "):
        return
    if not config.get("token") or not config.get("admin") or not config.get("accounts"):
        print("Not restarted. Complete Telegram settings [5] and add an account [6] first.")
        pause_result()
        return
    if service("restart"):
        print("Restart failed. Settings are saved. Check status [4].")
        pause_result()


def main():
    if os.getuid():
        sys.exit("Run sudo cfbot")
    while True:
        try:
            c = read_env(CONFIG.read_text()) if CONFIG.exists() else {"accounts": {}}
        except ValueError:
            c = {"accounts": {}, "invalid": True}
        option = menu(c)
        if not option or (c.get("invalid") and option not in ("0","2","4","5","9","10")):
            continue
        if option == "0":
            return
        if option in ("1", "2", "3", "4"):
            if option in ("1", "3") and (not c.get("token") or not c["accounts"]):
                print("Configure 5 and 6 first")
                pause_result()
                continue
            result = service({"1":"start","2":"stop","3":"restart","4":"status"}[option])
            if option == "4" or result:
                pause_result()
            continue
        if option == "11":
            try:
                if update():
                    cli = "/usr/local/sbin/cfbot"
                    os.execv(cli, [cli])
            except (OSError,ValueError,subprocess.SubprocessError) as exc:
                print("Update failed:",type(exc).__name__)
                pause_result()
            continue
        if option == "9":
            print("Ctrl+C to exit cfbot.")
            subprocess.run(["journalctl", "-u", "cftelegram.service", "-n", "20", "-f", "--no-pager"])
            continue
        if option == "10":
            if uninstall():
                return
            continue
        if option == "5":
            c = edit(c)
            if c is None:
                continue
        elif option in ("6","7"):
            print("Accounts:", ", ".join(c["accounts"]) or "None")
            name = input("Account label: ").strip()
            if not name or len(name)>48 or not name.isprintable():
                continue
            if name in c["accounts"] and input("Change existing entry? type yes: ") != "yes":
                continue
            if option == "6":
                token = input("Cloudflare API token: ").strip()
                if not token:
                    continue
                c["accounts"][name] = token
            else:
                c["accounts"].pop(name, None)
        elif option == "8":
            if not c.get("token"):
                print("Set the Telegram token first [5].")
                pause_result()
                continue
            bot = Bot(c)
            try:
                print("@"+bot.tg("getMe")["username"])
                bot.check_admin()
                print("Private admin chat OK")
                if bot.tg("getWebhookInfo").get("url"):
                    print("Webhook active. Polling requires a dedicated bot without a webhook.")
                for name in c["accounts"]:
                    bot.account = name
                    print(name, bot.cf("", per_page=5)["result_info"]["total_count"], "zones")
            except Problem as exc:
                print(str(exc))
            except Exception as exc:
                print(type(exc).__name__)
            pause_result()
            continue
        else:
            print("Choose a number from 0 to 11.")
            pause_result()
            continue
        try:
            save(c)
        except ValueError:
            print("Invalid settings. No changes saved.")
            pause_result()
            continue
        if option in ("5", "6"):
            prompt_restart(c)
        elif service("try-restart"):
            print("Check service status")
            pause_result()
        else:
            print("Saved. Active service reloaded.")


def run_cli():
    try:
        main()
    except (KeyboardInterrupt, EOFError):
        print()


if __name__ == "__main__":
    if sys.argv[1:] == ["--setup"]:
        if os.getuid():
            sys.exit("Run sudo cfbot --setup")
        try:
            first_setup()
        except (KeyboardInterrupt, EOFError):
            print("\nSetup interrupted. Use sudo cfbot" + ("" if CONFIG.exists() else " --setup"))
        sys.exit(0)
    if sys.argv[1:] == ["--migrate"]:
        old = CONFIG.with_name("settings.json")
        if old.exists():
            if CONFIG.exists():
                sys.exit("Both configurations exist. Check before migration.")
            save(json.loads(old.read_text()))
        sys.exit(0)
    run_cli()
