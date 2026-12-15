import json

import pytest

import web
import web_to_pdf


def test_save_url_まとめると_urlsが印に残る(tmp_path, monkeypatch):
    monkeypatch.setattr(web_to_pdf, "is_public_host", lambda h: True)
    inbox, output = tmp_path / "inbox", tmp_path / "output"
    inbox.mkdir()
    output.mkdir()
    name = web.save_url(
        "https://a.example/1", "まとめ", inbox, output, urls=["https://a.example/1", "https://b.example/2"]
    )
    data = json.loads(web_to_pdf.request_path(inbox, name).read_text(encoding="utf-8"))
    assert data["url"] == "https://a.example/1"
    assert data["urls"] == ["https://a.example/1", "https://b.example/2"]


def test_save_url_1つなら_urlsを残さない(tmp_path, monkeypatch):
    monkeypatch.setattr(web_to_pdf, "is_public_host", lambda h: True)
    inbox, output = tmp_path / "inbox", tmp_path / "output"
    inbox.mkdir()
    output.mkdir()
    name = web.save_url("https://a.example/1", "ひとつ", inbox, output)
    assert "urls" not in json.loads(web_to_pdf.request_path(inbox, name).read_text(encoding="utf-8"))


def test_save_url_同じURLの重なりは断る(tmp_path, monkeypatch):
    monkeypatch.setattr(web_to_pdf, "is_public_host", lambda h: True)
    with pytest.raises(ValueError):
        web.save_url(
            "https://a.example/1", "x", tmp_path, tmp_path, urls=["https://a.example/1", "https://a.example/1"]
        )


def test_convert_pending_まとめ印は_urlsを渡す(tmp_path):
    inbox, output = tmp_path / "inbox", tmp_path / "output"
    inbox.mkdir()
    output.mkdir()
    web_to_pdf.write_request(inbox, "m", "https://a.example/1", ["https://a.example/1", "https://b.example/2"])
    got = {}

    def fake(url, name, inbox, output, urls=None):
        got["urls"] = urls

    assert web_to_pdf.convert_pending(inbox, output, converter=fake) == [("m", None)]
    assert got["urls"] == ["https://a.example/1", "https://b.example/2"]
