#!/bin/sh
set -eu
cd "$(dirname "$0")"
test "$(id -u)" = 0 || { echo "Use sudo sh install.sh"; exit 1; }
repo="${1:-}"
if [ -n "$repo" ]; then
    echo "$repo" | grep -Eq '^[A-Za-z0-9][A-Za-z0-9-]{0,38}/[A-Za-z0-9_][A-Za-z0-9_.-]{0,99}$' || exit 2
fi
test -d /run/systemd/system || { echo "systemd required"; exit 1; }
test "$(systemctl --version | awk 'NR==1 {print $2}')" -ge 247
set --
for tool in python3 nano git; do
    command -v "$tool" >/dev/null || set -- "$@" "$tool"
done
test -s /etc/ssl/certs/ca-certificates.crt || set -- "$@" ca-certificates
if test "$#" -gt 0; then
    DEBIAN_FRONTEND=noninteractive apt-get install -y --no-upgrade "$@"
fi
python3 -c 'import sys; sys.exit(sys.version_info < (3, 10))' || { echo "Python 3.10+ required"; exit 1; }
python3 -B -m unittest -q test_bot
python3 -B -c 'import ast; ast.parse(open("manage.py",encoding="utf8").read())'
app=/opt/cftelegram
conf=/etc/cftelegram
cli=/usr/local/sbin/cfbot
unit=/etc/systemd/system/cftelegram.service
install -d -m 755 "$app" /usr/local/sbin
install -d -m 700 "$conf"
python3 -B -c 'from bot import CONFIG,read_env; read_env(CONFIG.read_text()) if CONFIG.exists() else None'
backup=$(mktemp -d)
active=0
attempted=0
systemctl is-active --quiet cftelegram.service && active=1
files="$app/bot.py $app/VERSION $app/test_bot.py $app/README.md $cli $unit $conf/github"
for f in $files; do
    if test -f "$f"; then cp -p "$f" "$backup/$(basename "$f")"; fi
done
finish() {
    code=$?
    trap - EXIT INT TERM
    if test "$code" -ne 0; then
        echo "Restoring previous installation" >&2
        if test "$attempted" = 1 && test "$active" = 0; then systemctl stop cftelegram.service || true; fi
        for f in $files; do
            old="$backup/$(basename "$f")"
            if test -f "$old"; then cp -p "$old" "$f"; else rm -f "$f"; fi
        done
        systemctl daemon-reload
        if test "$active" = 1; then systemctl restart cftelegram.service --no-block; fi
    fi
    rm -rf -- "$backup"
    exit "$code"
}
trap finish EXIT
trap 'exit 1' INT TERM
install -m 644 bot.py VERSION test_bot.py README.md "$app/"
install -m 755 manage.py "$cli"
"$cli" --migrate
if test -n "$repo"; then printf '%s\n' "$repo" > "$conf/github"; fi
cat >/etc/systemd/system/cftelegram.service <<'UNIT'
[Unit]
Description=Cloudflare Telegram DNS manager
After=network-online.target
ConditionPathExists=/etc/cftelegram/.env
[Service]
Type=notify
NotifyAccess=main
TimeoutStartSec=infinity
DynamicUser=yes
StateDirectory=cftelegram
StateDirectoryMode=0700
UMask=0077
LoadCredential=config:/etc/cftelegram/.env
ExecStart=/usr/bin/python3 -B /opt/cftelegram/bot.py
Restart=on-failure
RestartSec=10
NoNewPrivileges=yes
ProtectSystem=strict
ProtectHome=yes
PrivateTmp=yes
[Install]
WantedBy=multi-user.target
UNIT
systemctl daemon-reload
if ! test -f "$backup/cftelegram.service"; then systemctl enable cftelegram.service; fi
configured=$(python3 -B -c 'from bot import CONFIG,read_env
c = read_env(CONFIG.read_text()) if CONFIG.exists() else {}
print(int(bool(c.get("token") and c.get("admin") and c.get("accounts"))))')
if test "$active" = 1 || test "$configured" = 1; then
    attempted=1
    systemctl restart cftelegram.service --no-block
    sleep 3
    state=$(systemctl show -p ActiveState --value cftelegram.service)
    case "$state" in
        active) echo "Bot restarted and active." ;;
        activating)
            sub=$(systemctl show -p SubState --value cftelegram.service)
            test "$sub" = start || exit 1
            echo "Activating. Check Telegram readiness with cfbot option 4."
            ;;
        *) echo "Startup failed." >&2; exit 1 ;;
    esac
fi
if test -f "$conf/.env" && test -f "$conf/settings.json"; then
    rm -f "$conf/settings.json"
fi
# Setup is separate from the install transaction. Cancelling leaves cfbot installed.
trap - EXIT INT TERM
rm -rf -- "$backup"
if test "${CFBOT_MENU_UPDATE:-0}" != 1; then
    echo "Installed v$(cat VERSION)."
    if ! test -f "$conf/.env"; then
        if test -t 0; then
            "$cli" --setup
        else
            echo "Run sudo cfbot --setup in a terminal."
        fi
    fi
    echo "Manage the bot with sudo cfbot."
fi
