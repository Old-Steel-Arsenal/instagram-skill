---
name: instagram
description: Control an Instagram professional account through the official Graph API - post Reels and photo carousels, read/reply/hide/delete comments, turn comments on or off, read and answer DMs, per-post and account metrics with follower demographics. Also walks a user through first-time setup (Meta app, permissions, token) step by step. No business rules built in. Use for instagram, IG post, ins 发帖, ins 评论, ins 私信, set up instagram, 配置 ins, Instagram insights, IG API.
---

# Instagram (Graph API)

Script: `~/.claude/skills/instagram/instagram.py`. Python stdlib only, plus ffprobe/ffmpeg (Reels) and cloudflared (temporary public URL). The token lives in `~/.config/instagram-skill/config.json` (mode 600; override with `INSTAGRAM_CONFIG`).

**Before any other command, run `instagram.py doctor`.** If it reports no token, an expired token (`code 190`) or a ✗ permission the task needs, do the guided setup below first.

## Guided setup (hand-hold the user)

Use when the user asks to set up Instagram, or `doctor` shows something missing. Steps, wording and the error table are in `SETUP.md` in this folder: read it first and follow its numbering. How to run it:

- **One step per message.** Give only the current step: where to click, in plain words, in the user's language. End with its **✓ Check** as a question ("Do you see …?"), then wait. Never dump the whole guide at once.
- **Start where they are.** Run `doctor` first. If there is no token, ask one question: "Do you already have a Meta developer account, an app, or an Instagram token?" Route with the "Already have some of this?" table in SETUP.md. Someone with an `IG…` token goes straight to `setup --clipboard` + `doctor`, and gets no tour. A token starting `EAA` is Facebook Login and won't work: `setup` refuses it. Route them to add the Instagram use case in their existing app. If only a permission is missing, go to step 4, then 6 (a new token is required).
- **Verify, don't trust.** After step 0, 6 and 7, run `doctor` yourself and read the result back. After step 6 the proof is `doctor` showing `@username`.
- **Meta's dashboard changes often.** If what they see doesn't match the step, ask for a screenshot and adapt the step to what's actually on screen. Don't insist on the guide's button names.
- **The user does every login, consent and click in Meta and Instagram themselves.** Never ask for their Facebook or Instagram password. Don't tick permissions or accept terms for them. You may open the right page for them in a browser.
- **The token never goes through the chat.** Tell them to copy it, then run `instagram.py setup --clipboard` yourself (it prints only the first 4 characters). If they paste a token into the chat anyway: don't repeat it, store it with `setup --clipboard` once they have copied it, and tell them to generate a new token later, since the chat now holds it.
- Step 8 (Live mode) only matters for reading other people's comments and DMs; offer it, don't force it.
- Finish with `doctor` all ✓ for what they need, then show one harmless read (`media 3`) so they see it work.

```
python3 instagram.py setup [--clipboard]      # store the token: hidden prompt, or straight from the clipboard
python3 instagram.py status                   # account, token date, 24 h API publishing quota
python3 instagram.py doctor                   # setup checklist: tools, token, each permission, with fixes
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
- As a library (for code the user writes): `sys.path.insert(0, <this folder>); import instagram` -> `session()`, `api()`, `paged()`, `post_insights()`, `account_insights()` for reads; `publish_reel()`, `publish_carousel()`, `reply_to(go=True)`, `send_dm(go=True)` write. **Claude never calls the write functions directly** (no `python3 -c` / ad-hoc scripts): anything that publishes, sends, hides or deletes goes through the CLI with `--go`, after the user's yes, so it is visible and the confirmation hook can see it.
