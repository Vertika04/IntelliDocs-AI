"""Tests the real Ollama client against a tiny fake Ollama HTTP server."""
import json
import os
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, code, obj):
        body = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        self._send(200, {"models": [{"name": "qwen2.5:3b"}, {"name": "nomic-embed-text:latest"}]})

    def do_POST(self):
        req = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if req["model"] == "missing":
            return self._send(404, {"error": "model 'missing' not found"})
        if self.path == "/api/chat":
            self._send(200, {"message": {"content": " hello from " + req["model"] + " "}})
        else:
            self._send(200, {"embeddings": [[1.0, 0.0] for _ in req["input"]]})


class LlmClientTests(unittest.TestCase):
    def setUp(self):
        self.httpd = HTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        self.old = {k: os.environ.get(k) for k in ("OLLAMA_URL", "LLM_MODEL", "TRANSLATE_MODEL", "EMBED_MODEL")}
        os.environ.update(OLLAMA_URL=f"http://127.0.0.1:{self.httpd.server_port}", LLM_MODEL="qwen2.5:3b",
                          TRANSLATE_MODEL="aya", EMBED_MODEL="nomic-embed-text")
        from backend.config import get_settings
        get_settings.cache_clear()

    def tearDown(self):
        self.httpd.shutdown()
        for k, v in self.old.items():
            os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)
        from backend.config import get_settings
        get_settings.cache_clear()

    def test_chat_embed_status(self):
        from backend.services import llm
        self.assertEqual(llm.chat([{"role": "user", "content": "x"}]), "hello from qwen2.5:3b")
        self.assertEqual(llm.chat([{"role": "user", "content": "x"}], task="translate"), "hello from aya")  # separate translation model
        self.assertEqual(llm.embed(["a", "b"]), [[1.0, 0.0], [1.0, 0.0]])
        st = llm.status()
        self.assertTrue(st["reachable"] and st["llm_installed"] and st["embed_installed"])

    def test_missing_model_and_server_down(self):
        from backend.services import llm
        with self.assertRaises(llm.LLMUnavailable) as cm:
            llm.chat([{"role": "user", "content": "x"}], model="missing")
        self.assertIn("ollama pull missing", str(cm.exception))
        self.httpd.shutdown()
        os.environ["OLLAMA_URL"] = "http://127.0.0.1:1"
        from backend.config import get_settings
        get_settings.cache_clear()
        with self.assertRaises(llm.LLMUnavailable) as cm:
            llm.chat([{"role": "user", "content": "x"}])
        self.assertIn("ollama", str(cm.exception).lower())
        self.assertFalse(llm.status()["reachable"])


if __name__ == "__main__":
    unittest.main()
