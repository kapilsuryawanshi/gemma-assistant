"""Calls to Ollama, with a stand-in for it: reading ahead, and stopping one at any moment."""

import http.client
import json
import select
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
import requests

import ollama_client

CONNECTION = http.client.HTTPConnection  # (conftest.py takes it away)
DONE = json.dumps({"message": {"content": "Hi"}, "done": True})


@pytest.fixture
def ollama(monkeypatch):
    """A stand-in for Ollama that answers with server.answer once server.go is set. server.left: the caller hung up before that."""
    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            server.asked.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
            until = time.time() + 5
            while not server.go.wait(0.01) and time.time() < until:
                if select.select([self.connection], [], [], 0)[0]:  # nothing more is sent, so the caller hung up
                    server.left.set()
                    return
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
    server.asked, server.go, server.left, server.answer = [], threading.Event(), threading.Event(), (200, "{}")
    threading.Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.setattr(http.client, "HTTPConnection", CONNECTION)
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
    assert time.time() - began < 2 and ollama.left.wait(2)


def test_an_error_is_an_error(ollama):
    ollama.answer = (404, "model not found")
    ollama.go.set()
    with pytest.raises(RuntimeError, match="not found"):
        ollama_client.read_ahead("m", [])


HI = [{"role": "user", "content": "Hi"}]
CALLS = {"a question": lambda stop: ollama_client.ollama_chat("m", HI, cancel=stop),
         "functions": lambda stop: ollama_client.ollama_tools("m", HI, [], cancel=stop),
         "an answer": lambda stop: list(ollama_client.stream_chat("m", HI, cancel=stop))}


@pytest.mark.parametrize("call", CALLS)
def test_stop_works_before_the_first_word(ollama, call):
    """It's still reading the question, so nothing has come back yet."""
    stop, began = threading.Event(), time.time()
    threading.Timer(0.2, stop.set).start()
    try:
        assert CALLS[call](stop) == [] and call == "an answer"  # that one only ends
    except ollama_client.Interrupted:
        assert call != "an answer"
    assert ollama.asked and time.time() - began < 2
    assert ollama.left.wait(2)  # so the model is free for the next question


@pytest.mark.parametrize("call", CALLS)
def test_what_was_stopped_before_is_not_asked(ollama, call):
    stop = threading.Event()
    stop.set()
    try:
        CALLS[call](stop)
    except ollama_client.Interrupted:
        pass
    assert ollama.asked == []


def test_without_stop_it_answers(ollama):
    ollama.answer = (200, '{"message": {"content": "Oh "}}\n\n' + DONE)
    ollama.go.set()
    assert ollama_client.ollama_chat("m", HI, cancel=threading.Event()) == "Oh Hi" == "".join(ollama_client.stream_chat("m", HI))


@pytest.mark.parametrize("answer, error, said", [
    ((404, "model 'm' not found"), RuntimeError, "doesn't have the model"), ((200, '{"error": "out of memory"}'), RuntimeError, "something went wrong"),
    ((200, "{half"), requests.RequestException, "lost the connection")])
def test_what_goes_wrong_is_said(ollama, answer, error, said):
    ollama.answer = answer
    ollama.go.set()
    with pytest.raises(error) as e:
        ollama_client.ollama_chat("m", HI)
    assert said in ollama_client.what_went_wrong(e.value, "m")


def test_ollama_that_is_not_there(ollama, monkeypatch):
    monkeypatch.setattr(ollama_client, "OLLAMA", "http://127.0.0.1:1")
    with pytest.raises(requests.ConnectionError) as e:
        ollama_client.ollama_chat("m", HI)
    assert "can't reach Ollama" in ollama_client.what_went_wrong(e.value, "m")


def test_ollama_that_takes_too_long(ollama):
    with pytest.raises(requests.Timeout) as e:
        list(ollama_client.answers({}, timeout=0.2))
    assert "too long" in ollama_client.what_went_wrong(e.value, "m")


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
