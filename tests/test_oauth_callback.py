"""US4: the Google sign-in result page escapes everything it shows."""

from __future__ import annotations


def test_callback_error_text_is_escaped(isolated_drive_app):
    client, fake_drive, _cfg = isolated_drive_app

    def reject(_redirect_url: str):
        raise RuntimeError("Google OAuth error: <script>alert('x')</script>")

    fake_drive.finish_oauth_flow = reject

    resp = client.get("/api/drive/callback", params={"error": "<script>alert('x')</script>"})

    assert resp.status_code == 400
    assert "<script>alert" not in resp.text
    assert "&lt;script&gt;alert(&#x27;x&#x27;)&lt;/script&gt;" in resp.text
    assert "Connection Error" in resp.text


def test_callback_account_email_is_escaped(isolated_drive_app):
    client, fake_drive, _cfg = isolated_drive_app
    fake_drive.finish_oauth_flow = lambda _url: {"user_email": '<img src=x onerror="steal()">@example.com'}

    resp = client.get("/api/drive/callback", params={"code": "abc", "state": "xyz"})

    assert resp.status_code == 200
    assert "<img" not in resp.text
    assert "&lt;img src=x onerror=&quot;steal()&quot;&gt;@example.com" in resp.text
    assert "Google Drive Connected" in resp.text


def test_callback_plain_email_is_shown(isolated_drive_app):
    client, fake_drive, _cfg = isolated_drive_app
    fake_drive.finish_oauth_flow = lambda _url: {"user_email": "owner@example.com"}

    resp = client.get("/api/drive/callback", params={"code": "abc"})

    assert resp.status_code == 200
    assert "<strong>owner@example.com</strong>" in resp.text
