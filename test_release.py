import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import manage
from bot import read_env


class ReleaseTests(unittest.TestCase):
    def test_setup_multi_account(self):
        answers = ["bad","123:abc","-9","42","main","tok1","y","main","other",
                   "invalid token","tok2","n","Y"]
        with tempfile.TemporaryDirectory() as d, patch.object(manage,"CONFIG",Path(d)/".env"), \
                patch("builtins.input",side_effect=answers), patch("builtins.print"), \
                patch("manage.service",return_value=0) as service:
            manage.first_setup()
            self.assertEqual(read_env(manage.CONFIG.read_text()),
                             dict(admin=42,token="123:abc",accounts={"main":"tok1","other":"tok2"}))
            service.assert_called_once_with("start")

    def test_setup_defer_and_reinstall(self):
        with tempfile.TemporaryDirectory() as d, patch.object(manage,"CONFIG",Path(d)/".env"), \
                patch("builtins.input",side_effect=["123:abc","42","main","tok","n","n"]), \
                patch("builtins.print"), patch("manage.service") as service:
            manage.first_setup()
            saved=manage.CONFIG.read_bytes()
            manage.first_setup()
            self.assertEqual(manage.CONFIG.read_bytes(),saved)
            service.assert_not_called()

    def test_setup_cancel(self):
        with tempfile.TemporaryDirectory() as d, patch.object(manage,"CONFIG",Path(d)/".env"), \
                patch("builtins.input",side_effect=["123:abc","42","main",KeyboardInterrupt]), \
                patch("builtins.print"), patch("manage.service") as service:
            self.assertRaises(KeyboardInterrupt,manage.first_setup)
            self.assertFalse(manage.CONFIG.exists())
            service.assert_not_called()

    def test_restart_after_save(self):
        config = dict(token="123:abc", admin=123, accounts={"Demo": "tok"})
        for option, answers, restart in [("5", ["", "Y"], True), ("5", ["n"], False),
                                        ("6", ["New","token","y"], True),
                                        ("6", ["New","token","invalid","N"], False)]:
            with self.subTest(option=option, restart=restart), tempfile.TemporaryDirectory() as d, \
                    patch.object(manage, "CONFIG", Path(d)/".env"), \
                    patch.object(manage.os, "getuid", return_value=0, create=True), \
                    patch("manage.menu", side_effect=[option, "0"]), \
                    patch("manage.edit", return_value=config), patch("builtins.print"), \
                    patch("manage.service", return_value=0) as service:
                manage.save(config)
                with patch("builtins.input", side_effect=answers) as prompt:
                    manage.main()
                saved = read_env(manage.CONFIG.read_text())
                self.assertEqual(prompt.call_count,len(answers))
                if option=="6":
                    self.assertEqual(saved["accounts"]["New"],"token")
                if restart:
                    service.assert_called_once_with("restart")
                else:
                    service.assert_not_called()

    def test_incomplete_settings_stay_saved(self):
        with patch("manage.service") as service, patch("builtins.input",return_value="y"), \
                patch("manage.pause_result"), patch("builtins.print"):
            manage.prompt_restart({"accounts":{}})
            service.assert_not_called()

    def test_ctrl_c_exits_without_reopening_menu(self):
        with patch.object(manage, "main", side_effect=[KeyboardInterrupt, None]) as run, \
                patch("manage.service") as service, patch("builtins.print"):
            manage.run_cli()
            run.assert_called_once_with()
            service.assert_not_called()

    def test_roundtrip(self):
        config = dict(token="123:abc", admin=123, accounts={"Demo": "tok", "Second": "tok2"})
        self.assertEqual(read_env(manage.render(config)), config)
        self.assertEqual(read_env(Path(".env.example").read_text()), {"accounts": {}})

    def test_update(self):
        with tempfile.TemporaryDirectory() as d, patch.object(manage, "SOURCE", Path(d)/"github"), \
                patch("manage.subprocess.run") as run, patch("manage.subprocess.check_output", return_value="0"*40):
            def clone(cmd, **kwargs):
                if cmd[0]=="git":
                    path=Path(cmd[-1])
                    path.mkdir()
                    (path/"VERSION").write_text("2.0.0")
            run.side_effect=clone
            with patch("builtins.input",return_value="../invalid"):
                manage.update()
                run.assert_not_called()
            manage.SOURCE.write_text("demo/project")
            with patch("builtins.input",return_value="n"):
                self.assertFalse(manage.update())
                self.assertEqual(run.call_count,1)
            with patch("builtins.input",side_effect=["", "UPDATE", " Y "]) as prompt:
                self.assertTrue(manage.update())
                self.assertEqual(prompt.call_count,3)
                self.assertEqual(run.call_args.args[0],["sh","install.sh","demo/project"])
                self.assertEqual(run.call_args.kwargs["env"]["CFBOT_MENU_UPDATE"],"1")

    def test_update_menu(self):
        for updated in (True,False):
            with patch.object(manage.os,"getuid",return_value=0,create=True), \
                    patch("manage.menu",side_effect=["11","0"]), \
                    patch("manage.update",return_value=updated), \
                    patch("manage.os.execv") as launch, patch("manage.pause_result") as pause:
                manage.main()
                pause.assert_not_called()
                if updated:
                    launch.assert_called_once_with("/usr/local/sbin/cfbot",["/usr/local/sbin/cfbot"])
                else:
                    launch.assert_not_called()

    def test_interactive_menu(self):
        import io
        for enabled in (True, False):
            with patch.object(manage, "interactive_screen", return_value=enabled), \
                    patch.object(manage,"APP",Path(".")), patch("sys.stdout",new_callable=io.StringIO) as out, \
                    patch("manage.subprocess.run") as run, patch("builtins.input",return_value="0") as prompt:
                run.return_value.stdout="inactive"
                manage.menu({"accounts":{}})
                self.assertEqual(out.getvalue().startswith("\033[2J\033[H"),enabled)
                manage.pause_result()
                self.assertEqual(prompt.call_count,2 if enabled else 1)

    def test_ssh_terminal(self):
        with patch.dict("os.environ", TERM="dumb"), patch("sys.stdin.isatty",return_value=True), \
                patch("sys.stdout.isatty",return_value=True):
            self.assertTrue(manage.interactive_screen())

    @unittest.skipUnless(__import__("sys").platform=="linux","Linux installer")
    def test_restart_after_update(self):
        import subprocess
        script=Path("install.sh").read_text()
        block=script[script.index('if test "$active" = 1 ||'):script.index('if test -f "$conf/.env"')]
        for active,configured,state in ((0,0,"inactive"),(0,1,"activating"),(1,1,"active"),(1,1,"failed")):
            prefix=f"""active={active}; configured={configured}
sleep() {{ :; }}
systemctl() {{
    case "$3" in
      ActiveState) echo {state} ;;
      SubState) echo start ;;
      *) echo "$@" ;;
    esac
}}
"""
            run=subprocess.run(["sh","-ec",prefix+block],text=True,capture_output=True)
            self.assertEqual("restart cftelegram.service --no-block" in run.stdout,bool(active or configured))
            self.assertEqual("Bot restarted and active." in run.stdout,state=="active")
            self.assertEqual(run.returncode!=0,state=="failed")

    def test_nonblocking_start(self):
        with patch("manage.subprocess.run") as run:
            for action in ("start","restart","try-restart"):
                manage.service(action)
                self.assertIn("--no-block",run.call_args.args[0])

    @unittest.skipUnless(__import__("sys").platform=="linux","Linux notify socket")
    def test_systemd_signal(self):
        import socket
        from bot import service_status
        with tempfile.TemporaryDirectory() as d, socket.socket(socket.AF_UNIX,socket.SOCK_DGRAM) as receiver:
            addr=str(Path(d)/"notify")
            receiver.bind(addr)
            receiver.settimeout(2)
            with patch.dict("os.environ",NOTIFY_SOCKET=addr):
                service_status("Waiting")
                self.assertEqual(receiver.recv(1024),b"STATUS=Waiting")
                service_status("OK",ready=True)
                self.assertEqual(receiver.recv(1024),b"READY=1\nSTATUS=OK")
