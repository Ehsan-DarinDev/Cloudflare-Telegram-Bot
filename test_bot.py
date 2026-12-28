import unittest
from unittest.mock import Mock
from bot import Bot, Problem


class Tests(unittest.TestCase):
    def setUp(self):
        b = self.b = Bot(dict(admin=42, accounts={"demo":"fake"}))
        b.state = None
        b.tg = Mock()
        b.cf = Mock()
        b.account = "demo"
        b.domain = "example.org"
        b.path = "/zone/dns_records"
        b.back = Mock()
        self.msg = {"chat":{"id":42,"type":"private"},"from":{"id":42},"text":"/start"}

    def click(self):
        cb = {"message":self.msg,"from":{"id":42},"id":"1","data":next(iter(self.b.buttons))}
        self.b.handle({"callback_query":cb})
        return cb

    def test_zone_create(self):
        b = self.b
        b.cf.return_value = {"result":[{"name":"old.com","account":{"id":"a","name":"demo"}}],
                             "result_info":{"total_pages":1}}
        b.zones("demo")
        self.click()
        for bad in ["https://example.com", "127.0.0.1", "invalid", "a..com"]:
            b.handle({"message":dict(self.msg,text=bad)})
            self.assertTrue(b.pending)
        b.handle({"message":dict(self.msg,text="Example.org.")})
        self.assertEqual(b.cf.call_count,1)
        b.cf.return_value = {"result":{"id":"z","name_servers":["ns.test"]}}
        self.click()
        b.cf.assert_called_with("", "POST", {"name":"example.org","account":{"id":"a"},"type":"full"})
        self.assertIn("ns.test",b.tg.call_args.kwargs["text"])

    def test_empty_account(self):
        self.b.add_zone({})
        self.b.handle({"message":dict(self.msg,text="a"*32)})
        self.assertTrue(self.b.pending)
        self.b.cf.assert_not_called()

    def test_denied(self):
        for msg in [dict(self.msg,chat={"id":42,"type":"group"}),{**self.msg,"from":{"id":7}}]:
            self.b.handle({"message":msg})
        self.b.tg.assert_not_called()

    def test_add_once(self):
        b = self.b
        b.create()
        b.handle({"message":dict(self.msg,text="MX @ mx.example.org 10")})
        b.cf.assert_not_called()
        cb = self.click()
        b.handle({"callback_query":cb})
        b.cf.assert_called_once_with(b.path,"POST",dict(type="MX",name=b.domain,content="mx.example.org",priority=10,ttl=1))

    def test_changed(self):
        self.b.edit({"id":"r"},None)
        self.b.cf.return_value = {"result":{"id":"r","ttl":30}}
        with self.assertRaises(Problem):
            self.click()
        self.b.cf.assert_called_once_with(self.b.path+"/r")

    def test_edit_delete(self):
        for change,method in [({"ttl":300},"PATCH"),(None,"DELETE")]:
            old = {"id":"r","ttl":1}
            self.b.cf.return_value = {"result":old}
            self.b.edit(old,change)
            self.click()
            self.b.cf.assert_called_with(self.b.path+"/r",method,change)

    def test_cancel(self):
        self.b.parse("A www 192.0.2.1")
        key = next(iter(self.b.buttons))
        self.b.home()
        self.assertNotIn(key,self.b.buttons)
        self.b.cf.assert_not_called()

    def test_bulk_restore(self):
        import tempfile
        from pathlib import Path
        b = self.b
        with tempfile.TemporaryDirectory() as d:
            b.state = Path(d)
            b.base = "/zone"
            row = dict(id="r",name="example.org",type="A",content="192.0.2.1")
            b.all_items = Mock(side_effect=[[dict(id="zone",name="example.org")],[row],[row]])
            b.swap("192.0.2.1 192.0.2.2")
            b.cf.assert_not_called()
            self.click()
            b.cf.assert_called_once_with(b.path+"/batch","POST",{"patches":[dict(id="r",content="192.0.2.2")]})
            file = next((b.state/"zone").glob("*.json"))
            b.all_items = Mock(return_value=[dict(row,content="192.0.2.2")])
            b.restore(file)
            self.click()
            b.cf.assert_called_with(b.path+"/batch","POST",{"puts":[row]})

    def test_stale_batch(self):
        b = self.b
        b.all_items = Mock(return_value=[dict(id="r")])
        b.plan([("/z","example.org",[],{"posts":[dict(name="example.org")]})],"test",b.home)
        self.click()
        b.cf.assert_not_called()

    def test_delete_requires_name(self):
        self.b.remove_zone()
        self.assertRaises(Problem,self.b.pending,"other.org")
        self.b.cf.assert_not_called()

    def test_wrong_host(self):
        self.b.url_prompt()
        self.assertRaises(Problem,self.b.pending,"https://notexample.org/file")
        self.b.cf.assert_not_called()

    def test_watch(self):
        import tempfile
        from pathlib import Path
        b = self.b
        with tempfile.TemporaryDirectory() as d:
            b.state = Path(d)
            b.notify()
            b.tg.assert_not_called()
            (b.state/"watch").write_text("{}")
            b.all_items = Mock(return_value=[dict(name="example.org",status="active")])
            b.notify()
            b.notify()
            self.assertEqual(b.tg.call_count,1)
            b.all_items.return_value[0]["status"]="pending"
            b.notify()
            self.assertEqual(b.tg.call_count,2)
            self.assertIn("pending",b.tg.call_args.kwargs["text"])

    def press(self, label):
        rows = self.b.tg.call_args.kwargs["reply_markup"]["inline_keyboard"]
        key = next(x["callback_data"] for row in rows for x in row if x["text"].startswith(label))
        self.b.handle({"callback_query":{"message":self.msg,"from":{"id":42},"id":"1","data":key}})

    def send(self,value):
        self.b.handle({"message":dict(self.msg,text=value)})

    def test_wizard(self):
        b = self.b
        b.create()
        self.press("A •")
        self.press("www")
        self.send("invalid")
        self.send("192.0.2.3")
        self.press("🟠")
        b.cf.assert_not_called()
        self.press("تأیید")
        b.cf.assert_called_once_with(b.path,"POST",dict(type="A",name="www.example.org",content="192.0.2.3",proxied=True,ttl=1))

    def test_wizard_types(self):
        for kind,value in [("AAAA","2001:db8::1"),("CNAME","cdn.example.org"),("MX","mail.example.org"),("TXT","test 123"),("NS","ns.example.org")]:
            b=self.b
            b.cf.reset_mock()
            b.create()
            self.press(kind+" •")
            self.send("api")
            self.send(value)
            if kind=="MX":
                self.send("65536")
                self.press("10")
            b.cf.assert_not_called()
            self.press("تأیید")
            payload=b.cf.call_args.args[2]
            self.assertEqual(payload["content"],value)
            if kind=="MX":
                self.assertEqual(payload["priority"],10)

    def test_wizard_cancel(self):
        self.b.create()
        self.press("A •")
        self.press("دامنه اصلی")
        self.send("192.0.2.1")
        self.press("تغییر مقدار")
        self.press("لغو")
        self.b.cf.assert_not_called()

    def test_inline_flow(self):
        b=self.b
        b.tg.return_value={"message_id":88}
        self.msg["message_id"]=88
        b.create()
        self.press("A •")
        self.press("www")
        self.assertEqual(b.tg.call_args.args[0],"editMessageText")
        self.assertEqual(b.tg.call_args.kwargs["message_id"],88)
        self.assertEqual(sum(c.args[0]=="sendMessage" for c in b.tg.call_args_list),1)
        b.tg.return_value={"message_id":90}
        self.send("192.0.2.1")
        self.assertEqual(b.menu_id,90)
        self.assertEqual(b.tg.call_args.args[0],"editMessageReplyMarkup")
        self.assertEqual(b.tg.call_args.kwargs["message_id"],88)
        b.cf.assert_not_called()

    def test_stale_button(self):
        b=self.b
        b.create()
        key=next(iter(b.buttons))
        self.press("A •")
        pending=b.pending
        b.handle({"callback_query":{"message":self.msg,"from":{"id":42},"id":"1","data":key}})
        self.assertIs(b.pending,pending)
        self.assertEqual(b.tg.call_args.args[0],"answerCallbackQuery")

    def test_inline_pages(self):
        b=self.b
        self.msg["message_id"]=11
        b.tg.return_value={"message_id":11}
        apply=Mock()
        b.screen("a"*7001,[("apply",apply)])
        self.assertNotIn(apply,b.buttons.values())
        self.press("بعدی")
        self.assertNotIn(apply,b.buttons.values())
        self.press("بعدی")
        self.assertIn(apply,b.buttons.values())
        self.assertEqual(sum(c.args[0]=="sendMessage" for c in b.tg.call_args_list),1)

    def test_missing_menu(self):
        b=self.b
        from bot import Problem
        b.edit_id=10
        b.tg.side_effect=[Problem("Bad Request: message to edit not found"),{"message_id":11}]
        b.home()
        self.assertEqual(b.menu_id,11)

    def test_expired_callback(self):
        b=self.b
        b.create()
        keys=list(b.buttons)
        b.tg.side_effect=Problem("Bad Request: query is too old")
        self.click()
        self.assertEqual(keys,list(b.buttons))
        b.cf.assert_not_called()

    def test_parallel_zones(self):
        b=self.b
        zones=[dict(id=str(n),name=str(n)+".org") for n in range(5)]
        def rows(path=""):
            if not path:
                return zones
            return [dict(id=path.split("/")[1],type="A",content="192.0.2.1")]
        b.all_items=rows
        b.plan=Mock()
        b.swap("192.0.2.1 192.0.2.2")
        plans=b.plan.call_args.args[0]
        self.assertEqual(len(plans),5)
        for base,name,records,batch in plans:
            self.assertEqual(base,"/"+batch["patches"][0]["id"])
        b.cf.assert_not_called()

    def test_failed_storage(self):
        import tempfile
        from pathlib import Path
        from unittest.mock import patch
        from bot import atomic_write
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/"old"
            atomic_write(path,"ok")
            with patch("bot.os.fsync",side_effect=OSError):
                self.assertRaises(OSError,atomic_write,path,"new")
            self.assertEqual(path.read_text(),"ok")
            self.assertEqual(list(path.parent.iterdir()),[path])

    def test_security_partial(self):
        b=self.b
        b.base="/zone"
        def get(path):
            if path.endswith("ssl"):
                raise Problem("unavailable")
            return dict(result=dict(value="on"))
        b.cf.side_effect=get
        b.security()
        self.assertEqual(b.cf.call_count,3)
        self.assertEqual(len(b.buttons),4)

    def test_language_persisted(self):
        from tempfile import TemporaryDirectory
        from unittest.mock import patch
        with TemporaryDirectory() as d, patch.dict("os.environ", STATE_DIRECTORY=d):
            b=self.b=Bot(self.b.config)
            b.tg=Mock()
            b.home()
            self.press("🌐")
            self.press("English")
            self.assertIn("Cloudflare Manager", b.tg.call_args.kwargs["text"])
            self.assertEqual(Bot(b.config).lang,"en")
            self.send("/language")
            self.press("فارسی")
            self.assertEqual(Bot(b.config).lang,"fa")

    def test_english_record(self):
        b=self.b
        self.send("/language")
        self.press("English")
        b.create()
        self.press("TXT")
        self.press("Root domain")
        self.send("آزمایش")
        self.assertIn("Value • آزمایش", b.tg.call_args.kwargs["text"])
        self.press("Confirm")
        self.assertEqual(b.cf.call_args.args[2]["content"],"آزمایش")
        self.assertIn("Done",b.tg.call_args.kwargs["text"])

    def test_english_pages(self):
        b=self.b
        b.lang="en"
        b.cf.return_value={"result":[],"result_info":{"total_pages":2}}
        b.zones("demo")
        self.press("Next")
        self.assertIn("Page 2",b.tg.call_args.kwargs["text"])
        self.press("Previous")
        self.press("🛠")
        self.assertIn("Bulk changes",b.tg.call_args.kwargs["text"])

    def test_language_admin_only(self):
        self.b.handle({"message":dict(self.msg,text="/language",**{"from":{"id":7}})})
        self.b.tg.assert_not_called()

    def test_telegram_readiness(self):
        from unittest.mock import patch
        bot={"is_bot":True}
        chat={"type":"private","id":42}
        for failure in ([Problem("Unauthorized")], [bot,Problem("chat not found")],
                        [bot,dict(chat,id=99)], [bot,dict(chat,type="group")],
                        [bot,chat,Problem("Conflict")], [TimeoutError()]):
            self.b.tg.side_effect=failure+[bot,chat,[{"update_id":18}]]
            with patch("bot.service_status") as signal, patch("bot.time.sleep") as sleep, patch("builtins.print"):
                self.assertEqual(self.b.wait_for_telegram(),[{"update_id":18}])
                sleep.assert_called_once_with(5)
                ready=[c for c in signal.call_args_list if c.kwargs.get("ready")]
                self.assertEqual(ready,[signal.call_args_list[-1]])
                self.assertEqual(self.b.tg.call_args.args[0],"getUpdates")

    def test_unready_no_credentials(self):
        from unittest.mock import patch
        from bot import start
        path=Mock()
        path.read_text.return_value="ADMIN_CHAT_ID=invalid"
        with patch("bot.service_status") as status, patch("bot.time.sleep",side_effect=KeyboardInterrupt), patch("builtins.print"):
            self.assertRaises(KeyboardInterrupt,start,path)
            self.assertFalse(status.call_args.kwargs.get("ready"))

    def test_first_update_is_processed(self):
        from unittest.mock import patch
        self.b.tg.side_effect=[{"is_bot":True},{"type":"private","id":42},[{"update_id":65}],KeyboardInterrupt()]
        self.b.handle=Mock()
        with patch("bot.service_status"):
            self.assertRaises(KeyboardInterrupt,self.b.run)
        self.b.handle.assert_called_once_with({"update_id":65})
        self.assertEqual(self.b.tg.call_args.kwargs["offset"],66)

    def test_activity_language(self):
        from tempfile import TemporaryDirectory
        from pathlib import Path
        with TemporaryDirectory() as d:
            b=self.b
            b.state=Path(d)
            b.account="delete"
            b.log("example.org حذف")
            b.log("example.org افزودن")
            b.log("Removed domain example.net")
            before=(b.state/"history").read_bytes()
            b.lang="en"
            b.history()
            text=b.tg.call_args.kwargs["text"]
            self.assertIn("delete • example.org • DNS record deleted", text)
            self.assertIn("DNS record added", text)
            self.assertIn("Domain removed", text)
            b.lang="fa"
            b.history()
            self.assertIn("دامنه حذف شد", b.tg.call_args.kwargs["text"])
            self.assertEqual((b.state/"history").read_bytes(),before)

    def test_activity_unknown_unchanged(self):
        line="01-01 10:00 • demo • example.org ssl full → strict"
        self.assertEqual(self.b.format_activity(line),line)
