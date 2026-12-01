# Setup (about 15 minutes, once)

You make a private Meta app that only you use, give it access to your Instagram account, and store one token on this computer. Nothing is submitted for review.

In Claude Code you can just say **"set up instagram"** and Claude walks you through these steps one at a time, checking each one before moving on.

Each step ends with a **✓ Check**: don't move on until it's true.

## Already have some of this?

Run step 0 (`doctor`) first in every case, then jump in here:

| You already have | Start at |
|---|---|
| An **Instagram Login token** (starts with `IG`, from "API setup with Instagram login") | Step 6, part 2: copy it, run `setup --clipboard`, then step 7 |
| A Meta app with the **Instagram** use case, account already connected | Step 4 (check the permissions), then step 6 |
| A Meta app, but **without** the Instagram use case | App dashboard → **Add use case** → "Manage messaging & content on Instagram", then step 4 |
| A Meta **developer account**, no app yet | Step 3 |
| A **Facebook Login token** (starts with `EAA`, e.g. from Graph API Explorer or a Page integration) | Won't work here: this tool talks to `graph.instagram.com`, which only takes Instagram Login tokens. In the same app add the Instagram use case and do steps 4–6. |

Two things to know if you reuse an existing app:
- A token only carries the permissions that were ticked **when it was generated**. If `doctor` shows ✗ on a permission, add it (step 4) and generate a **new** token (step 6). An old token won't pick it up.
- If the app is in Development mode, only accounts with a role on it work. Your account must be the admin, a developer or an Instagram tester (step 5).

---

## Step 0 – Tools on this computer

```bash
python3 ~/.claude/skills/instagram/instagram.py doctor
```

Install whatever the **Tools** section marks ✗ (on a Mac: `brew install ffmpeg cloudflared`). The token check will fail at this point; that's expected.

✓ Check: every tool shows ✓ (`sips` is only needed on macOS for carousels).

## Step 1 – Instagram professional account

Phone: Instagram → your profile → ☰ → **Settings and activity** → **Account type and tools**.

- If you see **Switch to personal account**, you're already professional. Skip ahead.
- Otherwise tap **Switch to professional account** and pick **Business** or **Creator**. It's free and reversible.

✓ Check: the account type is Business or Creator.

## Step 2 – Meta developer account

On a computer, open https://developers.facebook.com/apps and log in with Facebook. The first time, it asks you to register as a developer: accept the terms and verify your phone or email.

✓ Check: you see the **Apps** page with a **Create app** button.

## Step 3 – Create the app

1. Click **Create app**.
2. App name: anything, for example `My IG Publisher`. Contact email: yours. Click **Next**.
3. Use case: **Manage messaging & content on Instagram**. Click **Next**.
4. Business portfolio: **I don't want to connect a business portfolio yet** is fine. Click **Next**.
5. Click through the requirements screen, then **Create app**. Re-enter your Facebook password if asked.

✓ Check: you're on the app's dashboard and the left menu has **Instagram** (or **Use cases → Customize**).

## Step 4 – Pick the permissions

Left menu: **Use cases** → **Manage messaging & content on Instagram** → **Customize** → **Permissions and features**. Make sure these are added:

| Permission | Needed for |
|---|---|
| `instagram_business_basic` | everything |
| `instagram_business_content_publish` | posting Reels and carousels |
| `instagram_business_manage_comments` | reading, replying to, hiding and deleting comments |
| `instagram_business_manage_insights` | post and account metrics |
| `instagram_business_manage_messages` | reading and answering DMs |

✓ Check: all five show as added (or "Ready for testing").

## Step 5 – Connect your Instagram account

Left menu: **Instagram** → **API setup with Instagram login**.

1. Section **"Generate access tokens"** → **Add account**. A pop-up asks you to log in to Instagram. Log in with the account you'll post from and allow the permissions.
2. **If it says you need to be a tester first:**
   - In the app: **App roles** → **Roles** → **Add people** → **Instagram tester** → type your Instagram username.
   - On the phone: Instagram → Settings → **Website permissions** → **Apps and websites** → **Tester invites** → **Accept**. On some versions this is only under instagram.com → Settings → Apps and websites, in a browser.
   - Back in the app, click **Add account** again.

✓ Check: your Instagram username is listed under "Generate access tokens".

## Step 6 – Generate the token and store it

1. Click **Generate token** next to your username. Log in again if asked, tick the permissions, then **copy** the long string. It starts with `IG` and is usually 180+ characters.
2. **Don't paste the token into a chat or a document.** Store it straight from the clipboard:

```bash
python3 ~/.claude/skills/instagram/instagram.py setup --clipboard
```

   Or run `setup` without `--clipboard` and paste the token at the hidden prompt.

✓ Check: it prints `Saved to … @yourname`. You can clear the clipboard now: copy any other text.

## Step 7 – Check everything

```bash
python3 ~/.claude/skills/instagram/instagram.py doctor
```

✓ Check: the token and every permission you need show ✓. For each ✗, see the table below.

## Step 8 (only for comments and DMs from other people) – Switch the app to Live

In development mode, Meta only returns comments and messages from people who have a role on your app, so `comments` and `dms` come back empty for real followers.

1. Left menu: **App settings → Basic**. Fill in a **Privacy policy URL** and a **User data deletion** URL (any page on your site that explains it is fine), plus a category and an app icon. Click **Save**.
2. At the top of the dashboard, flip **App mode** from **Development** to **Live**.

Posting works without this step.

✓ Check: `instagram.py comments <a post with comments>` lists other people's comments.

---

## When something goes wrong

| What you see | What it means / what to do |
|---|---|
| `code 190` | Token expired or revoked (60 days unused, password changed, app removed). Redo step 6. |
| `doctor` ✗ on one permission (`code 10` or `code 200`) | That permission wasn't added or ticked. Add it in step 4, then redo step 6: a new token is needed after adding permissions. |
| "Insufficient developer role" / tester error | Do the tester part of step 5. |
| `comments` / `dms` empty, but the post has comments | App is still in Development mode. Do step 8. |
| `dm` refused: "24 h reply window is closed" | Meta rule: you can only reply within 24 h of the person's last message. |
| `code 9004` / "media could not be fetched" when posting | The temporary tunnel was slow. Just run the same command again. |
| `cloudflared gave no temporary URL` | Network blocks Cloudflare quick tunnels. Try another network, or check `cloudflared --version`. |

## Later

- The token lives in `~/.config/instagram-skill/config.json` (readable only by you; set `INSTAGRAM_CONFIG` to move it). It's refreshed automatically once it's 20 days old, as long as you use the script at least every 60 days.
- To revoke access: delete the app at developers.facebook.com, or in Instagram → Settings → Apps and websites → remove it.
