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

# caption limits
assert ig.caption_spec_issues("#a " * 31)[0] and not ig.caption_spec_issues("ok #a @b")[0]
print("ok")
