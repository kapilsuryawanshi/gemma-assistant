"""Reading ahead: the call to Ollama that can be stopped halfway."""

import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

import ollama_client


@pytest.fixture
def ollama(monkeypatch):
    """A stand-in for Ollama that answers with server.answer once server.go is set."""
    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            server.asked.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
            server.go.wait(5)
            status, text = server.answer
            try:
                self.send_response(status)
                self.end_headers()
                self.wfile.write(text.encode())
            except OSError:
                pass  # it was stopped

        def log_message(self, *_):
            pass
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.asked, server.go, server.answer = [], threading.Event(), (200, "{}")
    threading.Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.setattr(ollama_client, "OLLAMA", f"http://127.0.0.1:{server.server_port}")
    yield server
    server.go.set()
    server.shutdown()
    server.server_close()


def test_it_reads_all_of_it(ollama):
    ollama.go.set()
    assert ollama_client.read_ahead("m", [{"role": "user", "content": "Hi"}], lambda: False) is True
    assert ollama.asked[0]["options"]["num_predict"] == 1


def test_it_can_be_stopped_while_ollama_reads(ollama):
    began = time.time()
    assert ollama_client.read_ahead("m", [], lambda: bool(ollama.asked)) is False
    assert time.time() - began < 2


def test_an_error_is_an_error(ollama):
    ollama.answer = (404, "model not found")
    ollama.go.set()
    with pytest.raises(RuntimeError, match="not found"):
        ollama_client.read_ahead("m", [])


@pytest.mark.parametrize("model, all_of_it", [
    ({"size": 5, "size_vram": 5}, True), ({"size": 5, "size_vram": 3}, False), ({}, False)])
def test_is_the_model_all_on_the_graphics_card(monkeypatch, model, all_of_it):
    class Answer:
        def raise_for_status(self):
            pass

        def json(self):
            return {"models": [{"name": "gemma4:e2b", **model}]}
    monkeypatch.setattr(ollama_client.requests, "get", lambda *_a, **_k: Answer())
    assert ollama_client.all_on_graphics_card("gemma4:e2b") is all_of_it
