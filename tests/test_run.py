import socket
import subprocess
import sys

import run


def test_browser_opens_only_once_the_port_answers(monkeypatch):
    seen, opened = iter([False, False, True]), []
    monkeypatch.setattr(run, "answers", lambda: next(seen))
    monkeypatch.setattr(run.time, "sleep", lambda s: None)
    monkeypatch.setattr(run.webbrowser, "open", opened.append)
    run.open_when_ready()
    assert opened == [run.URL] and next(seen, None) is None


def test_browser_never_opens_when_the_server_never_answers(monkeypatch):
    opened = []
    monkeypatch.setattr(run, "answers", lambda: False)
    monkeypatch.setattr(run.webbrowser, "open", opened.append)
    run.open_when_ready(timeout=0.05)
    assert opened == []


def test_a_busy_port_ends_with_a_plain_sentence():
    s = socket.socket()
    try:
        s.bind((run.HOST, run.PORT))
    except OSError:
        pass  # something else already holds the port: the same situation
    else:
        s.listen()
    try:
        r = subprocess.run([sys.executable, "run.py"], capture_output=True, text=True, timeout=60)
    finally:
        s.close()
    assert r.returncode == 1 and "already answers" in r.stdout and "Traceback" not in r.stderr
