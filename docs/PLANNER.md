# NOVA Planner — Initial Raspberry Pi deployment

## Location
- Application: `https://nova.example.com:5074/calendar`
- Backend router: `nova/controllers/planner_controller.py`
- View: `nova/web/templates/planner.html`
- JS and CSS: `nova/web/static/js/planner.js`, `nova/web/static/css/planner.css`
- SQLite: `data/planner/planner.sqlite3` (private permissions, 0600)
- Encrypted OAuth refresh tokens: same database, Fernet key `data/planner/.token_key` (0600)
- Authentication: NOVA login session + existing Caddy mTLS. API rejects cross-origin changes.
- Data: local events, tasks, notes, income/expenses. Google Calendar source is separate and never changes local items without a user action.

## Google Calendar — one-time configuration
1. In Google Cloud, enable **Google Calendar API** for the OAuth project.
2. Use an authorized **Web application** OAuth client.
3. In the client settings, add the exact authorized redirect URI:
   `https://nova.example.com:5074/api/planner/google/callback`
4. The existing server startup already reads `.secrets/echo-google-oauth.env` (ECHO_GOOGLE_CLIENT_ID / ECHO_GOOGLE_CLIENT_SECRET). The planner reuses its *OAuth client* if specific `PLANNER_GOOGLE_CLIENT_ID`/ `PLANNER_GOOGLE_CLIENT_SECRET` are not provided. **It does not reuse ECHO account tokens.**
5. Request only `https://www.googleapis.com/auth/calendar.events`. Google may require configuring the scope and adding a test user on the OAuth consent screen.
6. In NOVA Planner select **Google 연결**, grant Calendar event access. A refresh token is encrypted in a private database.
7. New event dialog defaults to Google when connected. Select NOVA itself to keep an event local.
8. Google event lists refresh when the app opens, refreshes, or changes month. Only the **Google primary calendar** is currently used.
9. Google Calendar ↔ Samsung Calendar synchronization works for events stored on the Samsung Calendar *Google account*, not Samsung local-only items.

**Notes:** OAuth redirect requires access through the configured HTTPS/mTLS domain. If an existing Google client is reused, registering a new redirect URI is still mandatory. Revoking authorization on Google can require reconnecting. Tokens and secrets are not in the frontend or source control.

## Current limitations / next steps
- Built for web/PWA on PC, Android browser, iPad Safari. Android native widget APK **not yet built**.
- Only one Google primary calendar. No automatic push notifications yet.
- Local entries and Google entries are distinct; changing the store of an existing item is intentionally disabled.
- Offline edits, conflict handling for concurrent edits, import/export, budget categories and transaction charts are next-stage items.
- Google OAuth has not been authorized by a user until the OAuth redirect and consent are completed.
- Keep both `planner.sqlite3` and `.token_key` in private backups; losing the key prevents decrypting stored refresh tokens.

## Smoke tests
`curl -i http://127.0.0.1:8765/calendar` should return a login redirect without a session.
`curl -i http://127.0.0.1:8765/api/planner/entries` should return HTTP 401 without a session.
`curl -i http://127.0.0.1:8765/static/js/planner.js` should return HTTP 200.
