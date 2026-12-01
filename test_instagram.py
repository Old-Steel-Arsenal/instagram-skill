#!/usr/bin/env python3
"""Offline checks (no token, no network): `python3 test_instagram.py`."""
import os
import sys
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import instagram as ig  # noqa: E402

cfg = {"username": "shop", "access_token": "x", "ig_user_id": "1", "_me": (["1"], "shop")}
now = datetime.now(timezone.utc)
sent = []
ig.api_json = lambda cfg, path, body: sent.append((path, body)) or {"message_id": "m1"}


def inbox(age_h):
    ts = (now - timedelta(hours=age_h)).strftime("%Y-%m-%dT%H:%M:%S+0000")
    conv = {"id": "c1", "participants": {"data": [{"username": "shop", "id": "1"}, {"username": "bob", "id": "9"}]}}
    ig.conversations = lambda cfg: [conv]
    ig.thread = lambda cfg, cid, n=20: [{"created_time": ts, "from": {"id": "9", "username": "bob"}, "message": "hi"}]


def refused(fn, needle):
    try:
        fn()
    except SystemExit as e:
        assert needle in str(e), e
        return
    raise AssertionError("expected refusal: " + needle)


# DMs: dry run sends nothing; go sends JSON to the other participant; window, size and unknown person refused
inbox(2)
assert ig.send_dm(cfg, "@Bob", "thanks") is None and not sent
assert ig.send_dm(cfg, "bob", "thanks", go=True) == "m1"
assert sent == [("me/messages", {"recipient": {"id": "9"}, "message": {"text": "thanks"}})]
inbox(30)
refused(lambda: ig.send_dm(cfg, "bob", "late", go=True), "window")
refused(lambda: ig.send_dm(cfg, "bob", "x" * 1001), "bytes")
refused(lambda: ig.send_dm(cfg, "alice", "x"), "no conversation")
assert len(sent) == 1

# account renamed after setup: our participant is still recognised by id, so bob stays "them"
renamed = dict(cfg, username="old_name", _me=(["1"], "new_name"))
inbox(2)
assert ig.other_party(renamed, ig.conversations(renamed)[0])["id"] == "9"

# doctor: a missing optional permission is reported but doesn't fail; a missing publish permission does
import contextlib, io, json, tempfile  # noqa: E401,E402
fd, ig.CONFIG = tempfile.mkstemp(suffix=".json")
with os.fdopen(fd, "w") as f:
    json.dump(dict(cfg, _me=None, token_saved_at=now.isoformat()), f)
ig.shutil.which = lambda tool: "/bin/" + tool


def doctor_with(denied, posts=()):
    def fake_api(c, method, path, **p):
        if denied in path:
            raise RuntimeError("Instagram API GET %s failed: (#10) permission (code 10/None)" % path)
        return {"data": [{"id": i} for i in posts] if path == "me/media" else []}
    ig.api = fake_api
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        try:
            ig.cmd_doctor(None)
        except SystemExit as e:
            return e.code, out.getvalue()


code, text = doctor_with("conversations")
assert code == 0 and "✗ instagram_business_manage_messages" in text and "✓ instagram_business_basic" in text, text
code, text = doctor_with("content_publishing_limit")
assert code == 1 and "✗ instagram_business_content_publish" in text, text
code, text = doctor_with("comments")                     # no posts: comments permission can't be tested
assert "? instagram_business_manage_comments" in text and "✓ instagram_business_manage_comments" not in text, text
code, text = doctor_with("comments", posts=["m1"])       # with a post the missing permission shows
assert "✗ instagram_business_manage_comments" in text, text
os.unlink(ig.CONFIG)

# setup refuses a Facebook Login token (EAA...) before any network call
import types  # noqa: E402
ig.clipboard = lambda: "EAAGabc123"
ig.api = lambda *a, **k: (_ for _ in ()).throw(AssertionError("network called"))
with contextlib.redirect_stdout(io.StringIO()):
    refused(lambda: ig.cmd_setup(types.SimpleNamespace(clipboard=True)), "Facebook Login token")

# JPEG size from the SOF header (baseline and progressive), no sips
def fake_jpeg(sof, w, h):
    app0 = b"\xff\xe0" + (16).to_bytes(2, "big") + b"JFIF\x00" + b"\x00" * 9
    frame = sof + (17).to_bytes(2, "big") + b"\x08" + h.to_bytes(2, "big") + w.to_bytes(2, "big") + b"\x03" + b"\x00" * 9
    fd, path = tempfile.mkstemp(suffix=".jpg")
    with os.fdopen(fd, "wb") as f:
        f.write(b"\xff\xd8" + app0 + frame + b"\xff\xd9")
    return path


for sof in (b"\xff\xc0", b"\xff\xc2"):
    jp = fake_jpeg(sof, 1080, 1350)
    assert ig.jpeg_size(jp) == (1080, 1350)
    os.unlink(jp)

# tunnel: cloudflared that prints nothing fails after START_TIMEOUT instead of hanging
real_popen = ig.subprocess.Popen
ig.subprocess.Popen = lambda cmd, **kw: real_popen(["sleep", "30"], **kw)
ig.Tunnel.START_TIMEOUT = 1
d = tempfile.mkdtemp()
t0 = ig.time.time()
refused(lambda: ig.Tunnel(d).__enter__(), "no temporary URL")
assert ig.time.time() - t0 < 10
ig.subprocess.Popen = real_popen
os.rmdir(d)

# caption limits
assert ig.caption_spec_issues("#a " * 31)[0] and not ig.caption_spec_issues("ok #a @b")[0]
print("ok")
