#!/usr/bin/env python3
"""Offline checks (no token, no network): `python3 test_instagram.py`."""
import os
import sys
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import instagram as ig  # noqa: E402

cfg = {"username": "shop", "access_token": "x", "ig_user_id": "1"}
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

# doctor: a missing optional permission is reported but doesn't fail; a missing publish permission does
import contextlib, io, json, tempfile  # noqa: E401,E402
ig.CONFIG = tempfile.mktemp()
with open(ig.CONFIG, "w") as f:
    json.dump(dict(cfg, token_saved_at=now.isoformat()), f)
ig.shutil.which = lambda tool: "/bin/" + tool


def doctor_with(denied):
    def fake_api(c, method, path, **p):
        if denied in path:
            raise RuntimeError("Instagram API GET %s failed: (#10) permission (code 10/None)" % path)
        return {"data": []}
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
os.unlink(ig.CONFIG)

# setup refuses a Facebook Login token (EAA...) before any network call
import types  # noqa: E402
ig.clipboard = lambda: "EAAGabc123"
ig.api = lambda *a, **k: (_ for _ in ()).throw(AssertionError("network called"))
with contextlib.redirect_stdout(io.StringIO()):
    refused(lambda: ig.cmd_setup(types.SimpleNamespace(clipboard=True)), "Facebook Login token")

# caption limits
assert ig.caption_spec_issues("#a " * 31)[0] and not ig.caption_spec_issues("ok #a @b")[0]
print("ok")
