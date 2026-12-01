# First-time setup (about 10 minutes)

You create a private Meta app for yourself and get one token. The app can stay in development mode for publishing; no App Review needed.

## 1. Professional account

Instagram app -> Settings -> Account type and tools. It must say Business or Creator.

## 2. Create the app

1. Open https://developers.facebook.com/apps and log in (register as a developer if asked; free).
2. Create app -> use case **"Manage messaging & content on Instagram"** -> app type Business -> any name -> Create.
3. Left menu: **Instagram -> API setup with Instagram login**.

## 3. Add the account and generate a token

1. Under "Generate access tokens" click **Add account** and log in to the Instagram account.
   - If it asks for a tester first: **App roles -> Roles -> Add Instagram tester** with the username, then in the Instagram app: Settings -> Website permissions -> Apps and websites -> **Tester invites** -> accept. Then add the account again.
2. Permissions: at least `instagram_business_basic` and `instagram_business_content_publish`. Add `instagram_business_manage_comments` for `comments`/`reply`/`hide-comment`/`delete-comment`/`commenting`, `instagram_business_manage_insights` for `insights`/`account`, and `instagram_business_manage_messages` for `dms`/`thread`/`dm`. After adding a permission, generate a new token and run `setup` again.
3. Click **Generate token** next to the account and copy it (60-day long-lived token; the script refreshes it).
4. Reading other people's comments needs the app switched to **Live** mode (in development mode the comments edge only returns accounts with an app role). Live mode needs a privacy-policy URL and a data-deletion URL in App settings -> Basic.

## 4. Store it

```bash
python3 ~/.claude/skills/instagram/instagram.py setup
```

Paste the token and press Enter (input is hidden), or copy it first and just press Enter to read the clipboard. Don't paste tokens into a chat. Then:

```bash
python3 ~/.claude/skills/instagram/instagram.py status
```

## Later

- The token is in `~/.config/instagram-skill/config.json`, readable only by you. Set `INSTAGRAM_CONFIG` to keep it elsewhere.
- Unused for 60 days, or the Instagram password changed: the token dies; redo steps 3-4.
- To revoke: delete the app in the dashboard, or remove it under Instagram -> Settings -> Apps and websites.
