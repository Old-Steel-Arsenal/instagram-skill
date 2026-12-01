# instagram-skill

A [Claude Code](https://claude.com/claude-code) skill (and plain CLI) for running an Instagram professional account through Meta's official Graph API (Instagram API with Instagram Login): post Reels and photo carousels, read, reply to, hide and delete comments, turn comments on or off, read and answer DMs, pull per-post and account metrics (including follower demographics).

Not possible through this API: deleting a post (Facebook Login only) and editing a published caption.

- One Python file, standard library only. No third-party SDK, no hosted service: your token stays on your machine.
- Media goes to Meta through a short-lived [cloudflared](https://github.com/cloudflare/cloudflared) quick tunnel, so no S3 bucket or web server is needed.
- Off-spec videos are re-encoded to Meta's Reels spec with ffmpeg; good audio is copied untouched.
- Every write is a dry run unless you pass `--go`.

## Install

```bash
git clone https://github.com/Old-Steel-Arsenal/instagram-skill ~/.claude/skills/instagram
brew install ffmpeg cloudflared
```

Then get a token: in Claude Code say **"set up instagram"** and Claude walks you through it one step at a time, or follow [SETUP.md](SETUP.md) yourself. `python3 instagram.py doctor` checks tools, token and every permission and says what to fix.

## Use

```bash
python3 instagram.py status
python3 instagram.py reel clip.mp4 --caption-file caption.txt --cover cover.jpg          # dry run
python3 instagram.py reel clip.mp4 --caption-file caption.txt --cover cover.jpg --go     # post
python3 instagram.py carousel 1.jpg 2.jpg 3.jpg --caption "Three photos" --go
python3 instagram.py media 10
python3 instagram.py comments DfISX5MEjPT
python3 instagram.py reply DfISX5MEjPT someuser "Thanks!" --go
python3 instagram.py insights DfISX5MEjPT
python3 instagram.py account --days 30 --demographics country age
python3 instagram.py hide-comment DfISX5MEjPT spammer --go
python3 instagram.py dms
python3 instagram.py dm someuser "Thanks for reaching out!" --go
```

Offline self-test: `python3 test_instagram.py`.

In Claude Code, just ask ("post this Reel to Instagram", "reply to the comments on my last post"); [SKILL.md](SKILL.md) tells Claude to show you the caption and checks and wait for your go-ahead before anything is published.

As a library:

```python
import sys; sys.path.insert(0, "/path/to/instagram-skill")
import instagram
cfg = instagram.session()
rec = instagram.publish_reel(cfg, "clip.mp4", "caption", cover="cover.jpg")
print(rec["permalink"])
```

Requires macOS or Linux with Python 3.9+, `ffprobe`/`ffmpeg`, `cloudflared`, `curl` and `dig` (carousel image checks use macOS `sips`).

## License

MIT
