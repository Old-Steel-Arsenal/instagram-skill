---
name: instagram
description: Control an Instagram professional account through the official Graph API - account and quota status, post Reels, post photo carousels, list posts, read comments, reply under a comment, per-post metrics. No business rules built in - give it a video or images and a caption. Use for instagram, IG post, ins 发帖, ins 评论, reply to Instagram comments, Instagram insights, IG API.
---

# Instagram (Graph API)

Script: `~/.claude/skills/instagram/instagram.py`. Python stdlib only, plus ffprobe/ffmpeg (Reels) and cloudflared (temporary public URL). The token lives in `~/.config/instagram-skill/config.json` (mode 600; override with `INSTAGRAM_CONFIG`). First-time setup: `SETUP.md` in this folder.

```
python3 instagram.py setup                    # paste the token (hidden), or press Enter to read the clipboard
python3 instagram.py status                   # account, token date, 24 h API publishing quota
python3 instagram.py reel <video> --caption-file caption.txt [--cover cover.jpg] [--collab USER...] [--go]
python3 instagram.py carousel a.jpg b.jpg ... --caption-file caption.txt [--containers-only | --go]
python3 instagram.py media [N]                # newest N posts: date, shortcode, type, first caption line
python3 instagram.py comments <shortcode>     # comments and existing replies
python3 instagram.py reply <shortcode> <username> "text" [--match "part of their comment"] [--go]
python3 instagram.py insights <shortcode>     # views, reach, likes, comments, shares, saves, watch time, skip rate
python3 instagram.py account [--days 7] [--demographics age gender country city] [--timeframe this_month]
                                              # followers/following/posts + reach, views, engagement, follows/unfollows
python3 instagram.py commenting <shortcode> on|off [--go]                 # the only edit the API allows on a post
python3 instagram.py hide-comment <shortcode> <username> [--match S] [--show] [--go]
python3 instagram.py delete-comment <shortcode> <username> [--match S] [--go]
python3 instagram.py dms [N]                  # conversations, newest first, with the last message
python3 instagram.py thread <username> [N]    # messages with one person
python3 instagram.py dm <username> "text" [--go]    # reply only, within 24 h of their last message
```

Not possible with this token: **deleting a post** (Meta only offers it through Instagram API with Facebook Login, graph.facebook.com + a Page-linked token) and **editing a published caption** (no login type supports it). Delete it in the app instead.

## Rules

- **Posting, carousels and replies are two-step.** Run without `--go` first, show the user the caption, the check results and the cover, and wait for a clear "post it". Then add `--go`. A post is public; confirm each one on its own, an earlier yes for a different post does not count.
- **DMs, comment hiding/deleting and the comments switch are writes too**: dry run, show the user exactly what will be sent or changed, wait for a yes, then `--go`. A DM speaks for the account owner; draft it, never send unreviewed text. `dm` only works within 24 h of the person's last message (Meta's window) and caps text at 1000 bytes. `delete-comment` cannot be undone; prefer `hide-comment`.
- `reply` prefixes `@username`, refuses when our account already replied under that comment, and refuses when 0 or 2+ comments match (use `--match`).
- The script only enforces Meta's hard limits: caption <=2200 chars, <=30 hashtags, <=20 mentions; Reels video spec; carousel images JPEG, <=8 MB, aspect 4:5 to 1.91:1. House rules (words to avoid, links, language) belong to the caller.

## Troubleshooting

- Reels: `POST /{ig_user_id}/media` (REELS + video_url + cover_url + caption) -> poll `status_code` until FINISHED -> `POST /{ig_user_id}/media_publish`. Carousels create one `is_carousel_item` container per image, then a CAROUSEL container, then publish.
- Meta only fetches media from public URLs. The script serves the files from 127.0.0.1 (no directory listing) through a cloudflared quick tunnel under a random path and closes it right after. A new tunnel name takes ~30 s to resolve; the script asks 1.1.1.1 directly to dodge a cached NXDOMAIN.
- Off-spec video is re-encoded (x264 crf 17, maxrate 22M); AAC <=48 kHz audio is copied untouched.
- Long-lived tokens last 60 days; the script refreshes after 20. `code 190` = token invalid, run `setup` again. `code 9004` or "media could not be fetched" = tunnel hiccup, run again.
- The API has no scheduling; use a scheduled task that runs `--go` at the time.
- As a library: `sys.path.insert(0, <this folder>); import instagram` -> `session()`, `api()`, `paged()`, `publish_reel()`, `publish_carousel()`, `reply_to()`, `post_insights()`.
