#!/usr/bin/env python3
"""Instagram account control through the official Graph API (Instagram API with Instagram Login).

  python3 instagram.py setup                                   # paste the long-lived token once (hidden input)
  python3 instagram.py status                                  # account, token age, 24 h publishing quota
  python3 instagram.py doctor                                  # setup checklist: tools, token, each permission
  python3 instagram.py reel <video> --caption-file F [--cover C] [--go]   # Reel; dry run without --go
  python3 instagram.py carousel <img> <img>... --caption-file F [--go]   # 2-20 photos
  python3 instagram.py media [N]                               # newest N posts with shortcodes
  python3 instagram.py comments <shortcode>                    # comments + replies on one post
  python3 instagram.py reply <shortcode> <username> "text" [--match S] [--go]
  python3 instagram.py insights <shortcode>                    # views/reach/likes/saves/shares... of one post
  python3 instagram.py account [--days N] [--demographics ...] # account totals + follower demographics
  python3 instagram.py commenting/hide-comment/delete-comment  # comment moderation ([--go])
  python3 instagram.py dms / thread <user> / dm <user> "text"  # DMs; dm only within 24 h of their message

Meta only pulls video/image URLs from the public internet, so publishing serves the files for a few
minutes through a cloudflared quick tunnel under a random path, then shuts it down.
Stdlib only (macOS Python 3.9) + ffprobe/ffmpeg for Reels + cloudflared.
Library use: import instagram -> session(), api(), paged(), publish_reel(), publish_carousel(), reply_to(), post_insights().
"""
import argparse
import getpass
import http.server
import json
import os
import queue
import re
import secrets
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from functools import partial

CONFIG = os.path.expanduser(os.environ.get("INSTAGRAM_CONFIG", "~/.config/instagram-skill/config.json"))
GRAPH = "https://graph.instagram.com"
REFRESH_AFTER_DAYS = 20          # long-lived token lasts 60 days

# Meta Reels spec (IG User Media reference)
MAX_BYTES = 300 * 1024 * 1024
MAX_WIDTH = 1920
MAX_VBITRATE = 25_000_000
MIN_DUR, MAX_DUR = 3, 15 * 60
MAX_COVER_BYTES = 8 * 1024 * 1024
MAX_CAPTION, MAX_TAGS, MAX_MENTIONS = 2200, 30, 20
POST_METRICS = ["views", "reach", "likes", "comments", "shares", "saved", "total_interactions",
                "ig_reels_avg_watch_time", "reels_skip_rate"]


# ---------- config / api ----------

def load_config():
    if not os.path.exists(CONFIG):
        sys.exit("No token yet: run `python3 instagram.py setup` first (see SETUP.md)")
    with open(CONFIG) as f:
        return json.load(f)


def save_config(cfg):
    os.makedirs(os.path.dirname(CONFIG), mode=0o700, exist_ok=True)
    tmp = CONFIG + ".tmp"
    with open(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as f:
        json.dump(cfg, f, indent=2)
    os.replace(tmp, CONFIG)


def api(cfg, method, path, **params):
    """Graph API call; the token travels in the POST body / GET query as Meta documents."""
    ver = cfg.get("api_version", "")
    url = "%s/%s%s" % (GRAPH, ver + "/" if ver else "", path.lstrip("/"))
    params["access_token"] = cfg["access_token"]
    data = None
    if method == "GET":
        url += "?" + urllib.parse.urlencode(params)
    else:
        data = urllib.parse.urlencode(params).encode()
    req = urllib.request.Request(url, data=data, method=method)
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return json.loads(r.read().decode())
    except urllib.error.HTTPError as e:
        body = e.read().decode(errors="replace")
        try:
            err = json.loads(body).get("error", {})
            msg = "%s (code %s/%s)" % (err.get("message"), err.get("code"), err.get("error_subcode"))
        except ValueError:
            msg = body[:300]
        raise RuntimeError("Instagram API %s %s failed: %s" % (method, path, msg))


def maybe_refresh(cfg):
    saved = cfg.get("token_saved_at")
    if not saved:
        return
    age = (datetime.now(timezone.utc) - datetime.fromisoformat(saved)).days
    if age < REFRESH_AFTER_DAYS:
        return
    r = api(cfg, "GET", "refresh_access_token", grant_type="ig_refresh_token")
    cfg["access_token"] = r["access_token"]
    cfg["token_saved_at"] = datetime.now(timezone.utc).isoformat()
    save_config(cfg)
    print("Token refreshed (expires in %d days)" % (r.get("expires_in", 0) // 86400))


def session():
    cfg = load_config()
    maybe_refresh(cfg)
    return cfg


def paged(cfg, path, **params):
    """Every item of a paged edge."""
    after = None
    while True:
        p = dict(params, limit=50)
        if after:
            p["after"] = after
        r = api(cfg, "GET", path, **p)
        yield from r.get("data", [])
        after = (r.get("paging") or {}).get("cursors", {}).get("after")
        if not after or not (r.get("paging") or {}).get("next"):
            return


# ---------- caption / media specs ----------

def caption_spec_issues(text):
    """Meta's hard limits only. House rules (price words, language...) belong to the caller."""
    errors = []
    if len(text) > MAX_CAPTION:
        errors.append("caption is %d characters, limit %d" % (len(text), MAX_CAPTION))
    tags = re.findall(r"(?<!\w)#\w+", text)
    if len(tags) > MAX_TAGS:
        errors.append("%d hashtags, limit %d" % (len(tags), MAX_TAGS))
    mentions = re.findall(r"(?<![\w.])@[\w.]+", text)
    if len(mentions) > MAX_MENTIONS:
        errors.append("%d mentions, limit %d" % (len(mentions), MAX_MENTIONS))
    return errors, tags, mentions


def probe(path):
    out = subprocess.run(["ffprobe", "-v", "error", "-print_format", "json",
                          "-show_format", "-show_streams", path],
                         capture_output=True, text=True, check=True).stdout
    j = json.loads(out)
    v = next(s for s in j["streams"] if s["codec_type"] == "video")
    a = next((s for s in j["streams"] if s["codec_type"] == "audio"), None)
    num, den = (int(x) for x in v["r_frame_rate"].split("/"))
    return {
        "vcodec": v["codec_name"], "pix_fmt": v.get("pix_fmt"),
        "width": int(v["width"]), "height": int(v["height"]),
        "fps": num / den if den else 0,
        "vbitrate": int(v.get("bit_rate") or j["format"].get("bit_rate") or 0),
        "acodec": a["codec_name"] if a else None,
        "arate": int(a["sample_rate"]) if a else None,
        "duration": float(j["format"]["duration"]),
        "size": int(j["format"]["size"]),
    }


def moov_first(path):
    with open(path, "rb") as f:
        while True:
            hdr = f.read(8)
            if len(hdr) < 8:
                return False
            size, kind = int.from_bytes(hdr[:4], "big"), hdr[4:8]
            if kind == b"moov":
                return True
            if kind == b"mdat":
                return False
            if size == 1:
                size = int.from_bytes(f.read(8), "big")
                f.seek(size - 16, 1)
            elif size == 0:
                return False
            else:
                f.seek(size - 8, 1)


def video_issues(info, faststart):
    """(errors that need a re-encode, hard errors no re-encode can fix)"""
    fix, hard = [], []
    if info["vcodec"] not in ("h264", "hevc"):
        fix.append("video codec %s (needs H.264/HEVC)" % info["vcodec"])
    if info["pix_fmt"] not in ("yuv420p", "yuvj420p"):
        fix.append("pixel format %s (needs 4:2:0)" % info["pix_fmt"])
    if info["width"] > MAX_WIDTH:
        fix.append("width %d (max %d)" % (info["width"], MAX_WIDTH))
    if info["vbitrate"] > MAX_VBITRATE * 0.96:
        fix.append("video bitrate %.1f Mbps (max 25)" % (info["vbitrate"] / 1e6))
    if info["size"] > MAX_BYTES:
        fix.append("file %.0f MB (max 300)" % (info["size"] / 2**20))
    if not faststart:
        fix.append("moov atom not at the start of the file")
    if info["acodec"] and (info["acodec"] != "aac" or info["arate"] > 48000):
        fix.append("audio %s %s Hz (needs AAC <=48 kHz)" % (info["acodec"], info["arate"]))
    if not (23 <= info["fps"] <= 60.01):
        hard.append("frame rate %.2f (needs 23-60)" % info["fps"])
    if not (MIN_DUR <= info["duration"] <= MAX_DUR):
        hard.append("duration %.1f s (needs 3 s - 15 min)" % info["duration"])
    return fix, hard


def make_compliant(src, info, workdir):
    """Re-encode video only when needed; audio is copied untouched if it is already AAC ≤48k
    (keeps transient peaks exactly as mixed)."""
    dst = os.path.join(workdir, "video.mp4")
    vf = "scale='min(%d,iw)':-2,format=yuv420p" % MAX_WIDTH
    audio_ok = info["acodec"] == "aac" and info["arate"] <= 48000
    cmd = ["ffmpeg", "-v", "error", "-y", "-i", src, "-map", "0:v:0", "-map", "0:a:0?",
           "-c:v", "libx264", "-preset", "slow", "-crf", "17",
           "-maxrate", "22M", "-bufsize", "44M", "-vf", vf,
           "-g", str(int(round(info["fps"] * 2))), "-flags", "+cgop",
           "-c:a", "copy" if audio_ok else "aac", "-movflags", "+faststart", dst]
    if not audio_ok:
        cmd[cmd.index("-movflags"):cmd.index("-movflags")] = ["-ar", "48000", "-b:a", "320k"]
    print("Re-encoding to Meta's spec in a temp file (audio %s)..." % ("copied as is" if audio_ok else "to AAC 48k"))
    subprocess.run(cmd, check=True)
    return dst


def jpeg_size(path):
    """(width, height) from the JPEG's SOF header; stdlib only, works on any OS."""
    with open(path, "rb") as f:
        if f.read(2) != b"\xff\xd8":
            raise ValueError("not a JPEG")
        while True:
            b = f.read(1)
            if not b:
                raise ValueError("no SOF marker")
            if b != b"\xff":
                continue
            marker = f.read(1)
            while marker == b"\xff":                       # fill bytes
                marker = f.read(1)
            m = marker[0] if marker else 0
            if m in (0xD8, 0x01) or 0xD0 <= m <= 0xD7:      # markers without a length
                continue
            size = int.from_bytes(f.read(2), "big")
            if 0xC0 <= m <= 0xCF and m not in (0xC4, 0xC8, 0xCC):
                f.read(1)                                    # precision
                h = int.from_bytes(f.read(2), "big")
                w = int.from_bytes(f.read(2), "big")
                return w, h
            f.seek(size - 2, 1)


def image_issues(paths):
    """Carousel photo checks: 2-20 JPEGs, ≤8 MB, aspect 4:5 to 1.91:1. Prints one line per image."""
    blockers = []
    if not 2 <= len(paths) <= 20:
        blockers.append("a carousel needs 2-20 images, got %d" % len(paths))
    for path in paths:
        n = os.path.basename(path)
        if not re.search(r"\.jpe?g$", n, re.I):
            blockers.append("%s is not a JPEG (the Graph API only takes JPEG)" % n)
            continue
        if os.path.getsize(path) > MAX_COVER_BYTES:
            blockers.append("%s is over 8 MB" % n)
        try:
            w, h = jpeg_size(path)
        except (OSError, ValueError) as e:
            blockers.append("%s: can't read JPEG size (%s)" % (n, e))
            continue
        if not 0.8 - 0.01 <= w / h <= 1.91:
            blockers.append("%s is %dx%d, aspect must be between 4:5 and 1.91:1" % (n, w, h))
        print("  %s  %dx%d  %.1f MB" % (n, w, h, os.path.getsize(path) / 1e6))
    return blockers


# ---------- temporary public URL ----------

class Tunnel:
    """Serve one directory on 127.0.0.1 and expose it through a cloudflared quick tunnel."""
    START_TIMEOUT = 60   # seconds for cloudflared to print its URL

    def __init__(self, directory):
        self.directory = directory
        self.httpd = self.proc = None
        self.url = None

    def __enter__(self):
        if not shutil.which("cloudflared"):
            raise SystemExit("cloudflared is not installed: brew install cloudflared")
        handler = partial(_QuietHandler, directory=self.directory)
        self.httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
        port = self.httpd.server_address[1]
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        self.proc = subprocess.Popen(
            ["cloudflared", "tunnel", "--no-autoupdate", "--url", "http://127.0.0.1:%d" % port],
            stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
        lines = queue.Queue()
        threading.Thread(target=lambda: [lines.put(ln) for ln in self.proc.stderr], daemon=True).start()
        deadline = time.time() + self.START_TIMEOUT
        while not self.url and time.time() < deadline:
            try:
                line = lines.get(timeout=max(0.1, deadline - time.time()))
            except queue.Empty:
                break
            m = re.search(r"https://[a-z0-9-]+\.trycloudflare\.com", line)
            if m:
                self.url = m.group(0)
        if not self.url:
            self.__exit__(None, None, None)
            raise SystemExit("cloudflared gave no temporary URL within %d s" % self.START_TIMEOUT)
        return self

    def wait_reachable(self, path, timeout=300):
        """A fresh trycloudflare name takes ~30 s to appear in public DNS, and asking the local
        resolver too early caches NXDOMAIN (e.g. Tailscale's 100.100.100.100), so every later try failed.
        Ask 1.1.1.1 directly and check over curl --resolve, which never touches the local cache."""
        url = "%s/%s" % (self.url, path)
        host = self.url.split("//", 1)[1]
        end = time.time() + timeout
        while time.time() < end:
            time.sleep(4)
            ip = subprocess.run(["dig", "+short", host, "@1.1.1.1"], capture_output=True, text=True).stdout.split()
            ip = [x for x in ip if re.match(r"^[0-9.]+$", x)]
            if not ip:
                continue
            code = subprocess.run(["curl", "-s", "-I", "-m", "10", "-o", "/dev/null", "-w", "%{http_code}",
                                   "--resolve", "%s:443:%s" % (host, ip[0]), url], capture_output=True, text=True).stdout
            if code == "200":
                return url
        raise SystemExit("temporary URL %s never became reachable" % url)

    def __exit__(self, *exc):
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(10)
            except subprocess.TimeoutExpired:
                self.proc.kill()
        if self.httpd:
            self.httpd.shutdown()


class _QuietHandler(http.server.SimpleHTTPRequestHandler):
    def list_directory(self, path):          # never expose a listing
        self.send_error(404)

    def log_message(self, fmt, *args):
        sys.stderr.write("  [tunnel] %s\n" % (fmt % args))


# ---------- publishing ----------

def wait_container(cfg, cid, minutes=5, every=5):
    st, end = {}, time.time() + minutes * 60
    while time.time() < end:
        st = api(cfg, "GET", cid, fields="status_code,status")
        if st.get("status_code") in ("FINISHED", "ERROR", "EXPIRED"):
            return st
        time.sleep(every)
    return st


def publish_reel(cfg, video, caption, cover=None, info=None, ai_label=False, collab=None):
    """Post one Reel. Re-encodes first when the file breaks Meta's spec. Returns the post record."""
    info = info or probe(video)
    fix, hard = video_issues(info, moov_first(video))
    if hard:
        raise SystemExit("✗ " + "；".join(hard))
    serve = tempfile.mkdtemp(prefix="ig-")
    try:
        token = secrets.token_urlsafe(24)
        pub = os.path.join(serve, token)
        os.mkdir(pub)
        if fix:
            make_compliant(video, info, pub)
        else:
            os.symlink(os.path.abspath(video), os.path.join(pub, "video.mp4"))
        if cover:
            os.symlink(os.path.abspath(cover), os.path.join(pub, "cover.jpg"))
        with Tunnel(serve) as t:
            params = dict(media_type="REELS", video_url=t.wait_reachable("%s/video.mp4" % token),
                          caption=caption, share_to_feed="true")
            if cover:
                params["cover_url"] = t.wait_reachable("%s/cover.jpg" % token)
            if ai_label:
                params["is_ai_generated"] = "true"
            if collab:
                params["collaborators"] = json.dumps(collab)
            print("Creating container...")
            cid = api(cfg, "POST", "%s/media" % cfg["ig_user_id"], **params)["id"]
            print("Container %s, waiting for Meta to fetch and process..." % cid)
            st = wait_container(cfg, cid, minutes=15, every=15)
            if st.get("status_code") != "FINISHED":
                raise SystemExit("container status %s: %s" % (st.get("status_code"), st.get("status")))
        print("Publishing...")
        mid = api(cfg, "POST", "%s/media_publish" % cfg["ig_user_id"], creation_id=cid)["id"]
        got = api(cfg, "GET", mid, fields="permalink,media_product_type,timestamp")
        return {"media_id": mid, "permalink": got.get("permalink"),
                "media_product_type": got.get("media_product_type"), "published_at": got.get("timestamp"),
                "video": os.path.basename(video), "cover": os.path.basename(cover) if cover else None,
                "ai_label": bool(ai_label), "account": cfg.get("username")}
    finally:
        shutil.rmtree(serve, ignore_errors=True)


def publish_carousel(cfg, images, caption, collab=None, containers_only=False):
    """Post 2-20 JPEGs as one carousel. containers_only builds and checks containers without publishing
    (they expire after 24 h). Returns the post record, or None when containers_only."""
    serve = tempfile.mkdtemp(prefix="ig-")
    try:
        token = secrets.token_urlsafe(24)
        pub = os.path.join(serve, token)
        os.mkdir(pub)
        names = []
        for i, path in enumerate(images, 1):
            n = "%02d.jpg" % i
            os.symlink(os.path.abspath(path), os.path.join(pub, n))
            names.append(n)
        children = []
        with Tunnel(serve) as t:
            for path, n in zip(images, names):
                url = t.wait_reachable("%s/%s" % (token, n))
                cid = api(cfg, "POST", "%s/media" % cfg["ig_user_id"], image_url=url, is_carousel_item="true")["id"]
                st = wait_container(cfg, cid)
                if st.get("status_code") != "FINISHED":
                    raise SystemExit("%s container status %s: %s" % (os.path.basename(path), st.get("status_code"), st.get("status")))
                print("  %s -> container %s" % (os.path.basename(path), cid))
                children.append(cid)
        params = dict(media_type="CAROUSEL", children=",".join(children), caption=caption)
        if collab:
            params["collaborators"] = json.dumps(collab)
        parent = api(cfg, "POST", "%s/media" % cfg["ig_user_id"], **params)["id"]
        st = wait_container(cfg, parent)
        if st.get("status_code") != "FINISHED":
            raise SystemExit("carousel container status %s: %s" % (st.get("status_code"), st.get("status")))
        print("Carousel container %s ready" % parent)
        if containers_only:
            print("\n✓ API works (containers only, nothing published; they expire in 24 h)")
            return None
        print("Publishing...")
        mid = api(cfg, "POST", "%s/media_publish" % cfg["ig_user_id"], creation_id=parent)["id"]
        got = api(cfg, "GET", mid, fields="permalink,media_type,timestamp")
        return {"media_id": mid, "permalink": got.get("permalink"), "media_type": got.get("media_type"),
                "published_at": got.get("timestamp"), "slides": [os.path.basename(p) for p in images],
                "account": cfg.get("username")}
    finally:
        shutil.rmtree(serve, ignore_errors=True)


# ---------- posts / comments ----------
# The web Reel page turns "Reply" into a top-level @comment; the Graph API's
# /{comment-id}/replies nests it under the comment like the phone app does.

def media_id_for(cfg, shortcode):
    for m in paged(cfg, "me/media", fields="id,shortcode"):
        if m.get("shortcode") == shortcode:
            return m["id"]
    raise SystemExit("no post %s on this account" % shortcode)


def find_comment(cfg, mid, username, match=None):
    return [c for c in paged(cfg, "%s/comments" % mid, fields="id,text,from,replies{text,from,username}")
            if (c.get("from") or {}).get("username", "").lower() == username.lower()
            and (not match or match.lower() in c.get("text", "").lower())]


def our_replies(cfg, cid):
    # the replies edge drops from/username, so look each reply up by id
    ids = [rp["id"] for rp in api(cfg, "GET", "%s/replies" % cid, fields="id").get("data", [])]
    full = [api(cfg, "GET", i, fields="id,text,username") for i in ids]
    return [rp for rp in full if rp.get("username") == cfg.get("username")]


def reply_to(cfg, shortcode, username, text, match=None, go=False):
    """Reply under one person's comment. Refuses when it matches 0 or 2+ comments, or we already replied."""
    user = username.lstrip("@")
    text = text if text.startswith("@") else "@%s %s" % (user, text)
    errors = caption_spec_issues(text)[0]
    if errors:
        raise SystemExit("Not sent:\n  " + "\n  ".join(errors))
    mid = media_id_for(cfg, shortcode)
    hits = find_comment(cfg, mid, user, match)
    if len(hits) != 1:
        raise SystemExit("@%s has %d matching comments on %s; add --match with part of the comment text" % (user, len(hits), shortcode))
    c = hits[0]
    print("Comment: %s" % c.get("text", "").replace("\n", " "))
    print("Reply:   %s" % text)
    mine = our_replies(cfg, c["id"])
    if mine:
        raise SystemExit("Already replied to this comment: %s" % mine[0].get("text"))
    if not go:
        print("(dry run; add --go to send)")
        return None
    r = api(cfg, "POST", "%s/replies" % c["id"], message=text)
    print("Sent, reply id %s; our replies under that comment: %d" % (r.get("id"), len(our_replies(cfg, c["id"]))))
    return r.get("id")


def post_insights(cfg, mid, metrics=POST_METRICS):
    """All metrics in one call; if Meta rejects one (some are 'in development'), fall back one by one."""
    def parse(r):
        return {d["name"]: (d.get("values") or [{}])[0].get("value", (d.get("total_value") or {}).get("value"))
                for d in r.get("data", [])}
    try:
        return parse(api(cfg, "GET", "%s/insights" % mid, metric=",".join(metrics)))
    except RuntimeError:
        out = {}
        for m in metrics:
            try:
                out.update(parse(api(cfg, "GET", "%s/insights" % mid, metric=m)))
            except RuntimeError:
                pass
        return out


ACCOUNT_METRICS = ["reach", "views", "accounts_engaged", "total_interactions", "likes", "comments", "shares",
                   "saves", "profile_links_taps", "follows_and_unfollows", "profile_views", "website_clicks"]


def account_insights(cfg, days=7):
    """Account totals over the last `days` (≤30, Meta's since/until cap). One call per metric so a metric Meta
    rejects doesn't sink the rest. follows_and_unfollows is split into follows / unfollows."""
    until = int(time.time())
    since = until - min(days, 30) * 86400
    out = {}
    for metric in ACCOUNT_METRICS:
        extra = {"breakdown": "follow_type"} if metric == "follows_and_unfollows" else {}
        try:
            r = api(cfg, "GET", "%s/insights" % cfg["ig_user_id"], metric=metric, period="day",
                    metric_type="total_value", since=since, until=until, **extra)
        except RuntimeError as e:
            out[metric] = "error: %s" % str(e)[:100]
            continue
        for d in r.get("data", []):
            tv = d.get("total_value") or {}
            if extra:
                for b in (tv.get("breakdowns") or [{}])[0].get("results", []):
                    out[{"FOLLOWER": "follows", "NON_FOLLOWER": "unfollows"}.get(
                        b["dimension_values"][0], b["dimension_values"][0].lower())] = b["value"]
            else:
                out[metric] = tv.get("value")
    return out


def follower_demographics(cfg, breakdown, timeframe="this_month"):
    """Follower split by age / gender / country / city: {dimension: count}."""
    r = api(cfg, "GET", "%s/insights" % cfg["ig_user_id"], metric="follower_demographics", period="lifetime",
            metric_type="total_value", breakdown=breakdown, timeframe=timeframe)
    res = (((r.get("data") or [{}])[0].get("total_value") or {}).get("breakdowns") or [{}])[0].get("results", [])
    return {",".join(x["dimension_values"]): x["value"] for x in res}


# ---------- posts: comments switch, hide / delete comments ----------
# Deleting a post needs Instagram API with Facebook Login, and no login can edit a published caption:
# with this token the only change to a post itself is turning comments on or off.

def set_commenting(cfg, shortcode, enabled):
    return api(cfg, "POST", media_id_for(cfg, shortcode), comment_enabled="true" if enabled else "false")


def one_comment(cfg, shortcode, username, match=None):
    hits = find_comment(cfg, media_id_for(cfg, shortcode), username.lstrip("@"), match)
    if len(hits) != 1:
        raise SystemExit("@%s has %d matching comments on %s; add --match with part of the comment text"
                         % (username.lstrip("@"), len(hits), shortcode))
    return hits[0]


# ---------- direct messages ----------
# Sending is only allowed inside 24 h of the person's last message to us (Meta's messaging window).

DM_WINDOW = 24 * 3600
MAX_DM_BYTES = 1000


def api_json(cfg, path, body):
    """POST a JSON body with a Bearer token (the messaging endpoints take JSON, not form fields)."""
    ver = cfg.get("api_version", "")
    url = "%s/%s%s" % (GRAPH, ver + "/" if ver else "", path.lstrip("/"))
    req = urllib.request.Request(url, data=json.dumps(body).encode(), method="POST", headers={
        "Authorization": "Bearer %s" % cfg["access_token"], "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return json.loads(r.read().decode())
    except urllib.error.HTTPError as e:
        raise RuntimeError("Instagram API POST %s failed: %s" % (path, e.read().decode(errors="replace")[:300]))


def conversations(cfg):
    return list(paged(cfg, "me/conversations", platform="instagram",
                      fields="id,updated_time,participants,messages.limit(1){created_time,from,message}"))


def own_identity(cfg):
    """Ids and current username of our account (the username can change after setup)."""
    if "_me" not in cfg:
        me = api(cfg, "GET", "me", fields="id,user_id,username")
        cfg["_me"] = ([str(x) for x in (me.get("id"), me.get("user_id"), cfg.get("ig_user_id")) if x],   # list: cfg stays JSON-safe
                      (me.get("username") or "").lower())
    return cfg["_me"]


def other_party(cfg, conv):
    ids, name = own_identity(cfg)
    return next((p for p in (conv.get("participants") or {}).get("data", [])
                 if str(p.get("id")) not in ids and (p.get("username") or "").lower() != name), {})


def find_conversation(cfg, username):
    u = username.lstrip("@").lower()
    hits = [c for c in conversations(cfg) if other_party(cfg, c).get("username", "").lower() == u]
    if not hits:
        raise SystemExit("no conversation with @%s (they have to message the account first)" % u)
    return hits[0]


def thread(cfg, conv_id, n=20):
    r = api(cfg, "GET", conv_id, fields="messages.limit(%d){created_time,from,message}" % n)
    return list(reversed((r.get("messages") or {}).get("data", [])))


def send_dm(cfg, username, text, go=False):
    """Text DM to someone who wrote to us in the last 24 h. Dry run unless go."""
    if len(text.encode()) > MAX_DM_BYTES:
        raise SystemExit("message is %d bytes, limit %d" % (len(text.encode()), MAX_DM_BYTES))
    conv = find_conversation(cfg, username)
    them = other_party(cfg, conv)
    msgs = thread(cfg, conv["id"], 20)
    theirs = [m for m in msgs if (m.get("from") or {}).get("id") == them.get("id")]
    for m in msgs[-5:]:
        print("  [%s] %s: %s" % (m.get("created_time", "")[:16], (m.get("from") or {}).get("username", "?"),
                                 (m.get("message") or "").replace("\n", " ")))
    print("To @%s: %s" % (them.get("username"), text))
    if not theirs:
        raise SystemExit("@%s has never messaged us; Meta only allows replies" % them.get("username"))
    last = datetime.strptime(theirs[-1]["created_time"], "%Y-%m-%dT%H:%M:%S%z")
    age = (datetime.now(timezone.utc) - last).total_seconds()
    if age > DM_WINDOW:
        raise SystemExit("their last message is %.0f h old; the 24 h reply window is closed" % (age / 3600))
    if not go:
        print("(dry run; add --go to send)")
        return None
    r = api_json(cfg, "me/messages", {"recipient": {"id": them["id"]}, "message": {"text": text}})
    print("Sent, message id %s" % r.get("message_id"))
    return r.get("message_id")


# ---------- CLI ----------

def clean_token(raw):
    """Drop bracketed-paste markers, quotes, whitespace and anything non-printable."""
    raw = raw.replace("\x1b[200~", "").replace("\x1b[201~", "")
    return re.sub(r"[^A-Za-z0-9_\-|.]", "", raw)


def clipboard():
    for cmd in (["pbpaste"], ["wl-paste", "-n"], ["xclip", "-o", "-selection", "clipboard"]):
        if shutil.which(cmd[0]):
            return subprocess.run(cmd, capture_output=True, text=True).stdout
    sys.exit("No clipboard tool found (pbpaste / wl-paste / xclip); run `setup` in a terminal and paste instead")


def cmd_setup(args):
    token, src = "", "clipboard"
    if not args.clipboard:   # --clipboard: an agent can store the token without it ever passing through a chat
        print("Paste the long-lived Instagram token from the Meta app dashboard (input hidden) and press Enter,")
        print("or copy it first and just press Enter to read it from the clipboard:")
        token, src = clean_token(getpass.getpass("token: ")), "input"
    if not token:
        token, src = clean_token(clipboard()), "clipboard"
    if not token:
        sys.exit("No token received")
    print("Read %d characters from %s, starting %s..." % (len(token), src, token[:4]))
    if token.startswith("EAA"):   # Facebook Login / Graph API Explorer token: graph.instagram.com rejects it
        sys.exit("This is a Facebook Login token (starts with EAA). This tool needs an Instagram Login token "
                 "(starts with IG): in your app open Instagram > API setup with Instagram login > Generate token. "
                 "See SETUP.md, 'Already have some of this?'")
    cfg = {"access_token": token, "api_version": ""}
    try:
        me = api(cfg, "GET", "me", fields="user_id,username,account_type")
    except RuntimeError as e:
        sys.exit("%s\nAn Instagram-login token is usually 180+ characters and starts with IG; generate a new one in the dashboard and copy it again." % e)
    cfg.update(ig_user_id=str(me["user_id"]), username=me.get("username"),
               token_saved_at=datetime.now(timezone.utc).isoformat())
    save_config(cfg)
    print("Saved to %s (mode 600): @%s  id %s  type %s"
          % (CONFIG, me.get("username"), me["user_id"], me.get("account_type")))


TOOLS = [("ffprobe", "brew install ffmpeg", "reel"), ("ffmpeg", "brew install ffmpeg", "reel"),
         ("cloudflared", "brew install cloudflared", "reel, carousel"), ("curl", "install curl", "reel, carousel"),
         ("dig", "install bind / dnsutils", "reel, carousel")]
# (permission, what needs it, probe) - each probe is the cheapest read that needs only that permission;
# a probe returning UNKNOWN means it couldn't test (e.g. no posts yet)
UNKNOWN = object()


def _probe_comments(c):
    media = api(c, "GET", "me/media", fields="id", limit=1).get("data", [])
    if not media:
        return UNKNOWN
    return api(c, "GET", "%s/comments" % media[0]["id"], fields="id", limit=1)


PERMS = [
    ("instagram_business_basic", "everything", lambda c: api(c, "GET", "me", fields="username")),
    ("instagram_business_content_publish", "reel, carousel, status",
     lambda c: api(c, "GET", "%s/content_publishing_limit" % c["ig_user_id"], fields="quota_usage")),
    ("instagram_business_manage_comments", "comments, reply, hide/delete-comment, commenting",
     _probe_comments),
    ("instagram_business_manage_insights", "insights, account",
     lambda c: api(c, "GET", "%s/insights" % c["ig_user_id"], metric="reach", period="day",
                   metric_type="total_value", since=int(time.time()) - 2 * 86400, until=int(time.time()) - 86400)),
    ("instagram_business_manage_messages", "dms, thread, dm",
     lambda c: api(c, "GET", "me/conversations", platform="instagram", fields="id", limit=1)),
]


def cmd_doctor(_args):
    """Setup checklist: ✓ / ✗ per item with the fix. Exit 1 if anything needed for posting is missing."""
    bad = False
    print("Tools")
    for tool, fix, used in TOOLS:
        ok = bool(shutil.which(tool))
        bad |= not ok
        print("  %s %-12s %s" % ("✓" if ok else "✗", tool, "" if ok else "missing (%s; needed for %s)" % (fix, used)))
    print("Token")
    if not os.path.exists(CONFIG):
        print("  ✗ no token at %s: follow SETUP.md, then `instagram.py setup`" % CONFIG)
        sys.exit(1)
    cfg = load_config()
    age = (datetime.now(timezone.utc) - datetime.fromisoformat(cfg["token_saved_at"])).days if cfg.get("token_saved_at") else None
    print("  ✓ @%s, %s" % (cfg.get("username"), "save date unknown" if age is None else
                            "saved %d days ago (refreshed automatically after 20; dies at 60 if unused)" % age))
    print("Permissions")
    for perm, used, probe_fn in PERMS:
        try:
            if probe_fn(cfg) is UNKNOWN:
                print("  ? %-38s %s\n      can't test yet: the account has no posts" % (perm, used))
            else:
                print("  ✓ %-38s %s" % (perm, used))
        except RuntimeError as e:
            msg = str(e)
            hint = ("token expired or revoked: generate a new one, run setup" if "code 190" in msg else
                    "not granted: add it in the Meta app (Instagram > API setup), generate a new token, run setup")
            print("  ✗ %-38s %s\n      %s\n      %s" % (perm, used, hint, msg[:160]))
            bad |= perm in ("instagram_business_basic", "instagram_business_content_publish")
            if "code 190" in msg:
                break
    sys.exit(1 if bad else 0)


def cmd_status(_args):
    cfg = session()
    me = api(cfg, "GET", "me", fields="user_id,username,account_type,media_count")
    lim = api(cfg, "GET", "%s/content_publishing_limit" % cfg["ig_user_id"], fields="quota_usage,config")
    d = (lim.get("data") or [{}])[0]
    print("@%s (%s, %s posts)" % (me.get("username"), me.get("account_type"), me.get("media_count")))
    print("API posts in the last 24 h: %s / %s" % (d.get("quota_usage", "?"), (d.get("config") or {}).get("quota_total", "?")))
    print("Token saved at %s" % cfg.get("token_saved_at"))


def read_caption(args):
    if args.caption_file:
        if not os.path.isfile(args.caption_file):
            sys.exit("caption file not found: %s" % args.caption_file)
        with open(args.caption_file, encoding="utf-8") as f:
            return f.read().strip()
    return (args.caption or "").strip()


def show_caption(caption):
    errors, tags, mentions = caption_spec_issues(caption)
    print("Caption  %d chars, %d hashtags, mentions: %s" % (len(caption), len(tags), " ".join(mentions) or "none"))
    print("-" * 60 + "\n" + caption + "\n" + "-" * 60)
    return errors


def cmd_reel(args):
    caption = read_caption(args)
    info = probe(args.video)
    fix, hard = video_issues(info, moov_first(args.video))
    blockers = hard + show_caption(caption)
    if args.cover and os.path.getsize(args.cover) > MAX_COVER_BYTES:
        blockers.append("cover is over 8 MB")
    print("Video    %s  %dx%d  %.1f s  %.1f Mbps  %.0f MB" % (os.path.basename(args.video), info["width"], info["height"],
          info["duration"], info["vbitrate"] / 1e6, info["size"] / 2**20))
    print("Cover    %s" % (os.path.basename(args.cover) if args.cover else "(none, Meta uses the first frame)"))
    for s in fix:
        print("re-encode: " + s)
    for s in blockers:
        print("✗ " + s)
    if blockers:
        sys.exit("\n✗ Problems found, nothing posted")
    if not args.go:
        sys.exit("\n(dry run) add --go to post")
    rec = publish_reel(session(), args.video, caption, args.cover, info, args.ai_label, args.collab)
    print("\n✓ Published: %s" % rec["permalink"])


def cmd_carousel(args):
    caption = read_caption(args)
    blockers = image_issues(args.images) + show_caption(caption)
    for s in blockers:
        print("✗ " + s)
    if blockers:
        sys.exit("\n✗ Problems found, nothing posted")
    if not (args.go or args.containers_only):
        sys.exit("\n(dry run) add --go to post; --containers-only tests the API without publishing")
    rec = publish_carousel(session(), args.images, caption, args.collab, args.containers_only)
    if rec:
        print("\n✓ Published: %s" % rec["permalink"])


def cmd_media(args):
    cfg = session()
    for i, m in enumerate(paged(cfg, "me/media", fields="id,shortcode,timestamp,media_product_type,caption")):
        if i >= args.n:
            break
        first = (m.get("caption") or "").strip().split("\n")[0][:70]
        print("%s  %-12s %-6s %s" % (m.get("timestamp", "")[:10], m.get("shortcode"), m.get("media_product_type", ""), first))


def cmd_comments(args):
    cfg = session()
    mid = media_id_for(cfg, args.shortcode)
    for x in paged(cfg, "%s/comments" % mid, fields="text,timestamp,like_count,from,replies{text,from}"):
        who = (x.get("from") or {}).get("username", "?")
        print("[%s] %s (%d likes): %s" % (x.get("timestamp", "")[:10], who, x.get("like_count", 0), x.get("text", "").replace("\n", " ")))
        for rp in (x.get("replies") or {}).get("data", []):
            print("    ↳ %s：%s" % ((rp.get("from") or {}).get("username", "?"), rp.get("text", "").replace("\n", " ")))


def cmd_reply(args):
    reply_to(session(), args.shortcode, args.username, args.text, args.match, args.go)


def cmd_insights(args):
    cfg = session()
    for k, v in post_insights(cfg, media_id_for(cfg, args.shortcode)).items():
        print("%-28s %s" % (k, v))


def cmd_account(args):
    cfg = session()
    me = api(cfg, "GET", "me", fields="username,followers_count,follows_count,media_count")
    print("@%s  followers %s  following %s  posts %s" % (me.get("username"), me.get("followers_count"),
                                                          me.get("follows_count"), me.get("media_count")))
    print("last %d days:" % min(args.days, 30))
    for k, v in account_insights(cfg, args.days).items():
        print("  %-22s %s" % (k, v))
    for b in args.demographics or []:
        print("followers by %s (%s):" % (b, args.timeframe))
        try:
            rows = sorted(follower_demographics(cfg, b, args.timeframe).items(), key=lambda x: -x[1])
        except RuntimeError as e:
            print("  %s" % e)
            continue
        for k, v in rows[:15]:
            print("  %-22s %s" % (k, v))


def cmd_commenting(args):
    print("Comments on %s -> %s" % (args.shortcode, args.state))
    if not args.go:
        sys.exit("(dry run) add --go to change it")
    set_commenting(session(), args.shortcode, args.state == "on")
    print("Done")


def cmd_comment_mod(args):
    cfg = session()
    c = one_comment(cfg, args.shortcode, args.username, args.match)
    act = "delete" if args.cmd == "delete-comment" else ("show" if args.show else "hide")
    print("Comment: %s\nAction:  %s" % (c.get("text", "").replace("\n", " "), act))
    if not args.go:
        sys.exit("(dry run) add --go to %s it" % act)
    if act == "delete":
        api(cfg, "DELETE", c["id"])
    else:
        api(cfg, "POST", c["id"], hide="false" if args.show else "true")
    print("Done")


def cmd_dms(args):
    cfg = session()
    for c in conversations(cfg)[:args.n]:
        last = ((c.get("messages") or {}).get("data") or [{}])[0]
        print("%s  @%-22s %s: %s" % (c.get("updated_time", "")[:16], other_party(cfg, c).get("username", "?"),
                                    (last.get("from") or {}).get("username", "?"),
                                    (last.get("message") or "").replace("\n", " ")[:80]))


def cmd_thread(args):
    cfg = session()
    for m in thread(cfg, find_conversation(cfg, args.username)["id"], args.n):
        print("[%s] %s: %s" % (m.get("created_time", "")[:16], (m.get("from") or {}).get("username", "?"),
                               (m.get("message") or "").replace("\n", " ")))


def cmd_dm(args):
    send_dm(session(), args.username, args.text, args.go)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    su = sub.add_parser("setup", help="store the token")
    su.add_argument("--clipboard", action="store_true", help="read the token from the clipboard, no prompt")
    su.set_defaults(fn=cmd_setup)
    sub.add_parser("status").set_defaults(fn=cmd_status)
    sub.add_parser("doctor", help="check tools, token and every permission; says what to fix").set_defaults(fn=cmd_doctor)

    def caption_args(p):
        g = p.add_mutually_exclusive_group(required=True)
        g.add_argument("--caption-file", help="plain-text file used as the whole caption")
        g.add_argument("--caption", help="caption text")
        p.add_argument("--go", action="store_true", help="really post it")
        p.add_argument("--collab", nargs="+", metavar="USERNAME", help="collaborators, up to 3")

    rl = sub.add_parser("reel", help="post a Reel")
    rl.add_argument("video")
    rl.add_argument("--cover", help="cover JPEG (9:16)")
    rl.add_argument("--ai-label", action="store_true", help="mark as AI-generated")
    caption_args(rl)
    rl.set_defaults(fn=cmd_reel)
    cs = sub.add_parser("carousel", help="photo carousel, images in the order given")
    cs.add_argument("images", nargs="+")
    cs.add_argument("--containers-only", action="store_true", help="build containers to test the API, do not publish")
    caption_args(cs)
    cs.set_defaults(fn=cmd_carousel)
    md = sub.add_parser("media", help="newest posts")
    md.add_argument("n", nargs="?", type=int, default=10)
    md.set_defaults(fn=cmd_media)
    cm = sub.add_parser("comments", help="comments on one post")
    cm.add_argument("shortcode")
    cm.set_defaults(fn=cmd_comments)
    rp = sub.add_parser("reply", help="reply under one comment")
    rp.add_argument("shortcode", help="post shortcode, e.g. DfISX5MEjPT")
    rp.add_argument("username", help="commenter username")
    rp.add_argument("text", help="reply text (@commenter is added)")
    rp.add_argument("--match", help="part of the comment text, when the person left several")
    rp.add_argument("--go", action="store_true", help="really post it")
    rp.set_defaults(fn=cmd_reply)
    ins = sub.add_parser("insights", help="metrics of one post")
    ins.add_argument("shortcode")
    ins.set_defaults(fn=cmd_insights)
    ac = sub.add_parser("account", help="account totals: followers, reach, views, engagement, follows/unfollows")
    ac.add_argument("--days", type=int, default=7, help="window, max 30 (default 7)")
    ac.add_argument("--demographics", nargs="+", choices=["age", "gender", "country", "city"],
                    help="follower split by these")
    ac.add_argument("--timeframe", default="this_month", help="demographics timeframe (default this_month)")
    ac.set_defaults(fn=cmd_account)
    ce = sub.add_parser("commenting", help="turn comments on a post on or off")
    ce.add_argument("shortcode")
    ce.add_argument("state", choices=["on", "off"])
    ce.add_argument("--go", action="store_true", help="really change it")
    ce.set_defaults(fn=cmd_commenting)
    for name, hlp in (("hide-comment", "hide (or --show) one comment"), ("delete-comment", "delete one comment")):
        p = sub.add_parser(name, help=hlp)
        p.add_argument("shortcode")
        p.add_argument("username", help="commenter username")
        p.add_argument("--match", help="part of the comment text, when the person left several")
        if name == "hide-comment":
            p.add_argument("--show", action="store_true", help="unhide instead")
        p.add_argument("--go", action="store_true", help="really do it")
        p.set_defaults(fn=cmd_comment_mod)
    dl = sub.add_parser("dms", help="DM conversations, newest first")
    dl.add_argument("n", nargs="?", type=int, default=20)
    dl.set_defaults(fn=cmd_dms)
    th = sub.add_parser("thread", help="messages with one person")
    th.add_argument("username")
    th.add_argument("n", nargs="?", type=int, default=20)
    th.set_defaults(fn=cmd_thread)
    dm = sub.add_parser("dm", help="reply to a DM (only within 24 h of their last message)")
    dm.add_argument("username")
    dm.add_argument("text")
    dm.add_argument("--go", action="store_true", help="really send it")
    dm.set_defaults(fn=cmd_dm)
    args = ap.parse_args()
    args.fn(args)


if __name__ == "__main__":
    main()
