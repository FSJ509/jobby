"""AI services: keys, the model menu, and error messages. A small fake service on this computer; nothing touches the internet."""
import json, sys, tempfile, threading, unittest
from datetime import date, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import aiproviders as A, aisetup, app, keychain, workshop

KEY = "sk-ant-" + "x" * 30


class Fake(BaseHTTPRequestHandler):
    models = []; seen = []; answer = None
    def log_message(self, *a): pass
    def out(self, code, d, extra=()):
        b = json.dumps(d).encode(); self.send_response(code); self.send_header("Content-Length", str(len(b)))
        for k, v in extra: self.send_header(k, v)
        self.end_headers(); self.wfile.write(b)
    def do_GET(self):
        Fake.seen.append((self.path, dict(self.headers), None))
        if self.path.startswith("/moved"): return self.out(302, {}, [("Location", "/v1/models")])
        if (self.headers.get("x-api-key") or self.headers.get("Authorization", "")[7:]) != KEY: return self.out(401, {"error": {"message": "invalid x-api-key"}})
        self.out(200, {"data": Fake.models, "has_more": False})
    def do_POST(self):
        b = json.loads(self.rfile.read(int(self.headers["Content-Length"]))); Fake.seen.append((self.path, dict(self.headers), b))
        if b["model"] not in [m["id"] for m in Fake.models]: return self.out(404, {"type": "error", "error": {"type": "not_found_error", "message": "model: " + b["model"]}})
        if "temperature" in b: return self.out(400, {"error": {"message": "temperature is not supported for this model"}})
        self.out(*(Fake.answer or (200, {"stop_reason": "end_turn", "content": [{"type": "thinking", "thinking": ""}, {"type": "text", "text": "hello"}]})))


class AITests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.old = dict(A.CTX), app.DATA; app.DATA = Path(self.tmp.name); A.setup(app.DATA, "main"); A._session.clear()
        self.store = {}; Fake.seen = []; Fake.answer = None
        Fake.models = [{"id": "claude-opus-9", "display_name": "Claude Opus 9", "created_at": "2026-11-01T00:00:00Z", "max_tokens": 9000}, {"id": "claude-sonnet-9", "display_name": "Claude Sonnet 9", "created_at": "2026-10-01T00:00:00Z"}]
        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), Fake); threading.Thread(target=self.srv.serve_forever, args=(0.02,), daemon=True).start()
        self.base = f"http://127.0.0.1:{self.srv.server_port}"
        self.p = [mock.patch.dict(A.BY_ID, {"anthropic": {**A.BY_ID["anthropic"], "url": self.base}}), mock.patch.object(keychain, "usable", return_value=True),
                  mock.patch.object(keychain, "set", side_effect=lambda a, k, service: self.store.__setitem__((service, a), k) or True),
                  mock.patch.object(keychain, "get", side_effect=lambda a, service: self.store.get((service, a), "")),
                  mock.patch.object(keychain, "delete", side_effect=lambda a, service: self.store.pop((service, a), None) is not None)]
        for x in self.p: x.start()
        self.conf = {"provider": "anthropic", "mode": "anthropic", "model": "claude-opus-9"}
    def tearDown(self):
        for x in self.p: x.stop()
        self.srv.shutdown(); self.srv.server_close(); A.CTX.clear(); A.CTX.update(self.old[0]); app.DATA = self.old[1]; self.tmp.cleanup()
    def do(self, do, **k): return app.ai_models({"ai": self.conf, "do": do, **k})

    def test_connect_saves_key_only_in_the_password_store(self):
        r = self.do("connect", key=" " + KEY + "\n"); self.assertTrue(r["ok"], r)
        self.assertEqual(self.store, {("Jobby AI key", "main/anthropic"): KEY}); self.assertEqual(r["best"], "claude-opus-9")
        for f in Path(self.tmp.name).rglob("*"): self.assertNotIn(KEY, f.read_text())
        self.assertNotIn(KEY, json.dumps(r))
    def test_a_refused_key_is_not_saved(self):
        r = self.do("connect", key="sk-ant-wrongwrong"); self.assertFalse(r["ok"]); self.assertIn("did not accept the key", r["msg"]); self.assertEqual(self.store, {})
    def test_a_key_for_another_service_is_not_sent(self):
        r = self.do("connect", key="gsk_" + "a" * 30); self.assertEqual(r["meant"], "groq"); self.assertEqual(Fake.seen, [])
    def test_new_claude_models_work(self):
        """No temperature, and the thinking block that comes first is skipped."""
        self.do("connect", key=KEY); self.assertEqual(workshop.llm("hi", conf=self.conf), "hello")
        self.assertEqual(Fake.seen[-1][2]["max_tokens"], 9000)
    def test_discontinued_model_leaves_the_menu(self):
        self.do("connect", key=KEY); self.do("hide", ids=["claude-opus-9"]); Fake.models = Fake.models[1:]; r = self.do("refresh")
        self.assertEqual([m["id"] for g in r["groups"] for m in g["models"]], ["claude-sonnet-9"]); self.assertEqual(r["gone"][0]["id"], "claude-opus-9")
        self.assertEqual(r["state"], "gone"); self.assertEqual(r["best"], "claude-sonnet-9"); self.assertIn("no longer offers", A.alert(A.settle(self.conf)))
        self.assertNotIn("anthropic", A._load()["hidden"])
    def test_model_refused_while_in_use_leaves_the_menu_at_once(self):
        self.do("connect", key=KEY); Fake.models = Fake.models[1:]
        with self.assertRaises(RuntimeError) as e: workshop.llm("hi", conf=self.conf)
        self.assertIn("pick another model", str(e.exception)); self.assertEqual(A.model_state(A.settle(self.conf))[0], "gone")
    def test_a_failed_check_keeps_the_old_list(self):
        self.do("connect", key=KEY); Fake.models = []; r = self.do("refresh"); self.assertFalse(r["ok"]); self.assertEqual(len(r["groups"]), 2)
    def test_hidden_models_stay_hidden_after_refresh(self):
        self.do("connect", key=KEY); self.do("hide", ids=["claude-sonnet-9"]); r = self.do("refresh")
        self.assertEqual([m["id"] for g in r["groups"] for m in g["models"] if m["hidden"]], ["claude-sonnet-9"])
    def test_a_setting_problem_does_not_retire_the_model(self):
        self.do("connect", key=KEY); Fake.answer = 400, {"error": {"message": "This model does not accept top_k; the value is invalid"}}
        with self.assertRaises(RuntimeError) as e: workshop.llm("hi", conf=self.conf)
        self.assertIn("top_k", str(e.exception)); self.assertEqual(A.model_state(A.settle(self.conf))[0], "ok")
    def test_keys_never_follow_a_redirect_or_go_over_plain_http(self):
        a = {**A.settle({"provider": "custom", "mode": "openai", "url": self.base + "/moved"}), "model": ""}
        with self.assertRaises(A.AIError): A.fetch(a, KEY)
        self.assertEqual(len(Fake.seen), 1)
        with self.assertRaises(A.AIError) as e: A.fetch(A.settle({"provider": "custom", "mode": "openai", "url": "http://ai.example.com/v1"}), KEY)
        self.assertIn("not secure", str(e.exception))
    def test_known_service_ignores_a_different_address(self):
        self.assertEqual(A.settle({"provider": "openai", "mode": "openai", "url": "https://evil.example/v1"})["url"], "https://api.openai.com/v1")
    def test_custom_services_do_not_share_keys(self):
        one = A.settle({"provider": "custom", "mode": "openai", "url": "https://one.example/v1"}); two = A.settle({"provider": "custom", "mode": "openai", "url": "https://two.example/v1"})
        A.save_key(one, KEY); self.assertEqual(A.get_key(one), KEY); self.assertEqual(A.get_key(two), "")
    def test_old_settings_still_work(self):
        for old, want in (({"mode": "anthropic", "url": ""}, "anthropic"), ({"mode": "openai", "url": ""}, "openai"), ({"mode": "openai", "url": "https://openrouter.ai/api/v1/"}, "openrouter"),
                          ({"mode": "openai", "url": "http://localhost:1234/v1"}, "custom"), ({"mode": "ollama"}, "ollama"), ({}, "ollama"), ({"mode": "manual"}, "manual")):
            self.assertEqual(A.settle(old)["provider"], want, old)
        with mock.patch.dict("os.environ", {"JT_API_KEY": KEY}):
            self.assertEqual(A.get_key(A.settle({"mode": "anthropic"})), KEY)
            self.assertEqual(A.get_key(A.settle({"provider": "openai", "mode": "openai"})), "")       # an old Claude key is not handed to another company
    def test_local_server_needs_no_key(self):
        Fake.models = [{"id": "llama"}]
        with mock.patch.object(Fake, "do_GET", lambda s: s.out(200, {"data": Fake.models})):
            r = app.ai_models({"ai": {"provider": "custom", "mode": "openai", "url": self.base + "/v1"}, "do": "list"})
        self.assertTrue(r["ok"], r); self.assertEqual(r["best"], "llama")
    def test_deleting_a_profile_deletes_its_keys(self):
        self.do("connect", key=KEY); A.forget_all(["anthropic"], "other"); self.assertEqual(len(self.store), 1); A.forget_all(); self.assertEqual(self.store, {})
    def test_menu_keeps_only_chat_models_that_still_exist(self):
        soon = (date.today() + timedelta(days=9)).isoformat()
        got = A.tidy([{"id": "gpt-9", "created": 1790000000}, {"id": "gpt-9-pro"}, {"id": "text-embedding-3"}, {"id": "gpt-image-2"}, {"id": "whisper-1"}, {"id": "models/gemini-9-flash"}, {"id": "old", "deprecation": "2020-01-01T00:00:00Z"},
                      {"id": "soon", "expiration_date": soon}, {"id": "off", "active": False}, {"id": "ocr-ish", "capabilities": {"completion_chat": False}}, {"id": "a/pic", "architecture": {"output_modalities": ["image"]}}, None, {"id": ""}])
        self.assertEqual({m["id"] for m in got}, {"gpt-9", "gemini-9-flash", "soon"}); self.assertEqual(got[0]["id"], "gpt-9")
        self.assertEqual(next(m["ends"] for m in got if m["id"] == "soon"), soon)
    def test_groups(self):
        for mid, want in (("claude-opus-5-6", "Claude Opus"), ("gpt-5.2-mini", "GPT-5"), ("gemini-3.8-flash", "Gemini 3"), ("o3-mini", "o3"), ("meta-llama/llama-4", "Meta Llama"), ("mistral-large-latest", "Mistral")):
            self.assertEqual(A._group(mid), want)
    def test_settings_from_the_page_are_checked(self):
        self.assertIsNone(app.ai_fields({"mode": "evil"})); self.assertIsNone(app.ai_fields("x")); self.assertIsNone(app.ai_fields({"mode": "openai", "url": "http://[bad"}))
        self.assertNotIn("key", app.ai_fields({"mode": "anthropic", "provider": "anthropic", "key": KEY}))
    def test_connection_test(self):
        self.do("connect", key=KEY); Fake.answer = 200, {"content": [{"type": "text", "text": '```json\n{"bullet": "Filled 12 roles in 2023"}\n```'}]}
        self.assertEqual(aisetup.test(self.conf, workshop.llm, workshop.parse_json)["grade"], "good")


if __name__ == "__main__": unittest.main()
