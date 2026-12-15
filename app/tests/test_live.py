import threading
import time

from core import live


def test_ping_touches_signal_and_changes_mtime(tmp_path, monkeypatch):
    monkeypatch.setattr(live.repo_guard, "is_remote", lambda: False)
    sig = tmp_path / "w" / ".changed"
    live.ping(sig)
    first = sig.stat().st_mtime_ns
    live.ping(sig)
    assert sig.stat().st_mtime_ns > first


def test_ping_does_nothing_on_remote(tmp_path, monkeypatch):
    monkeypatch.setattr(live.repo_guard, "is_remote", lambda: True)
    sig = tmp_path / ".changed"
    live.ping(sig)
    assert not sig.exists()


def test_broadcast_reaches_subscribers_and_unsubscribe_stops_it():
    q = live.subscribe()
    assert q is not None
    assert live.broadcast() >= 1
    assert q.get(timeout=1) == "changed"
    live.unsubscribe(q)
    assert q not in live._clients


def test_subscribe_has_a_limit(monkeypatch):
    monkeypatch.setattr(live, "MAX_CLIENTS", 0)
    assert live.subscribe() is None


def test_watch_loop_broadcasts_when_signal_changes(tmp_path, monkeypatch):
    monkeypatch.setattr(live.repo_guard, "is_remote", lambda: False)
    monkeypatch.setattr(live, "WATCH_SECONDS", 0.05)
    sig = tmp_path / ".changed"
    stop, called = threading.Event(), []
    q = live.subscribe()
    t = threading.Thread(target=live.watch_loop, args=(lambda: called.append(1), sig, stop), daemon=True)
    t.start()
    time.sleep(0.2)
    live.ping(sig)
    try:
        assert q.get(timeout=2) == "changed"
        assert called
    finally:
        stop.set()
        live.unsubscribe(q)


def test_events_endpoint_streams_changed(monkeypatch):
    import http.client
    from http.server import ThreadingHTTPServer

    import web

    monkeypatch.setattr(web.repo_guard, "is_remote", lambda: False)
    server = ThreadingHTTPServer(("127.0.0.1", 0), web.Handler)
    port = server.server_address[1]
    monkeypatch.setattr(web, "ALLOWED_HOSTS", {f"127.0.0.1:{port}"})
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        conn.request("GET", "/events")
        res = conn.getresponse()
        assert res.status == 200
        assert res.getheader("Content-Type").startswith("text/event-stream")
        assert res.fp.readline().startswith(b"retry:")
        res.fp.readline()
        deadline = time.time() + 3
        while time.time() < deadline and live.broadcast() == 0:
            time.sleep(0.05)
        assert res.fp.readline() == b"event: changed\n"
        conn.close()
    finally:
        server.shutdown()


def test_events_is_404_on_remote(monkeypatch):
    import http.client
    from http.server import ThreadingHTTPServer

    import web

    monkeypatch.setattr(web.repo_guard, "is_remote", lambda: True)
    server = ThreadingHTTPServer(("127.0.0.1", 0), web.Handler)
    port = server.server_address[1]
    monkeypatch.setattr(web, "ALLOWED_HOSTS", {f"127.0.0.1:{port}"})
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        conn.request("GET", "/events")
        assert conn.getresponse().status == 404
    finally:
        server.shutdown()
