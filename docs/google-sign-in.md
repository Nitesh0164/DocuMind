# Sign in with Google

**Status: built, optional, and switched off by default.** With it switched off, the pages
show no Google button and the three Google routes answer 404. Login with email and
password always works, with or without it.

## Switch it on

1. **Google Cloud Console** > Google Auth Platform > Clients > Create client > *Web
   application*.
   - **Authorized JavaScript origins:** the address of the page, without a path. For local
     work add both `http://localhost` and `http://localhost:5173`. Google wants both.
   - **Authorized redirect URIs:** leave empty. We use the popup of Google, not a redirect.
   - Copy the **client ID**. It is public. No client secret is used anywhere.
2. In `.env` (never commit this file):
   ```
   GOOGLE_AUTH_ENABLED=true
   GOOGLE_CLIENT_ID=<your client ID>.apps.googleusercontent.com
   ```
3. Start the API again so that it reads the new values:
   ```bash
   docker compose up --detach --wait api
   ```
4. Check it. The answer must show your client ID, and not `{"google":null}`:
   ```bash
   curl http://localhost:8000/api/v1/auth/providers
   ```
5. Open **http://localhost:5173/login**. Use `localhost`, not `127.0.0.1`: Google compares
   the address of the page with the list of step 1, letter by letter.

To switch it off again, set `GOOGLE_AUTH_ENABLED=false` and repeat step 3. Accounts that
were made with Google stay in the database, but nobody can log in to them until it is on
again.

## How one login works

```
page                         our API                      Google
 | GET /auth/providers  ---->|  client ID, or null
 | POST /auth/google/nonce ->|  nonce + secret (Redis, 10 minutes, one use)
 | load Google's script, initialize(client ID, nonce), draw the button
 | click ------------------------------------------------> window of Google
 | <------------------------------------------------------ ID token (holds the nonce)
 | POST /auth/google  ------>|  1. check the token   2. use the nonce up
 |   {credential, secret}    |  3. find or make the account
 | <-------------------------|  access + refresh token, as after a password login
```

- **The token is checked on the server only:** signature (keys of Google, fetched from
  `https://www.googleapis.com/oauth2/v3/certs` and nowhere else), audience (our client ID),
  issuer, expiry, a verified email, and the stable account ID of Google (`sub`).
- **The nonce** ties the token to one login that our server has started. It works once,
  so a stolen token cannot be sent a second time.
- **The secret** ties the login to the browser that started it. It stays in the memory of
  the page. An attacker who starts a login in their own browser cannot finish it in
  somebody else's (login CSRF). A wrong secret does not use the nonce up.
- **No One Tap and no automatic sign-in.** Somebody always has to click.

## Account rules

| Situation | Result |
|---|---|
| The Google account is known (`users.google_sub`) | Login to that account |
| New Google account, email not in use | A new account with role `user`, without a password |
| New Google account, email belongs to a password account | 409, nothing is changed |

An account is found by the Google account ID, never by the email. A matching email alone
never links two accounts: whoever controls a mailbox today is not always the person who
registered with it. Linking by choice (log in with the password, then add Google) is not
built yet.

Documents, chats and roles of existing accounts are not touched. Google never gives
anybody the admin role.

## Limits

| Rule | Default | Counts |
|---|---|---|
| `RATE_LIMIT_GOOGLE_NONCE` | 30 in 60 s per address | Starts of a login (the page starts one when it opens) |
| `RATE_LIMIT_LOGIN` | 5 in 60 s per address | Logins, shared with the password login |
| `RATE_LIMIT_REGISTER` | 3 in 3600 s per address | New accounts, shared with the registration form |

If Redis does not answer, nobody can log in with Google (503). Nothing is let through
unchecked.

## What the user can see

| Answer | Message | Meaning |
|---|---|---|
| 401 `google_token_invalid` | The sign-in with Google did not work. Try again. | The token failed a check |
| 401 `google_nonce_invalid` | This sign-in with Google has expired. Please try again. | Nonce unknown, used, older than 10 minutes, or wrong secret |
| 403 `google_email_not_verified` | Google has not verified the email address of this account. | |
| 409 `account_exists` | An account with this email already exists. Log in with your email and password. | See the account rules |
| 429 `rate_limited` | Too many requests. Please try again in N seconds. | One of the limits |
| 503 `google_unavailable` | Google login is not available right now. Try again. | Keys of Google or Redis not reachable |

## Check it by hand

Needs a Google account whose email has no DocuMind account yet, and one password account.

1. **Registration:** open `/register`, click *Continue with Google*, choose the account.
   The app opens with your Google name in the header.
2. **Role:** the new account must have role `user` and no password:
   ```bash
   docker compose exec postgres sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -c "SELECT role, google_sub IS NOT NULL AS has_google, password_hash IS NULL AS no_password, created_at FROM users ORDER BY created_at DESC LIMIT 3"'
   ```
3. **Logout and login:** log out, click *Continue with Google* on `/login`. The same
   account opens. The number of users has not grown.
4. **Session:** press F5. You stay logged in. Close the tab and open the page again: the
   login page appears. This is the same for a password login: the refresh token lives in
   `sessionStorage`, which belongs to one tab.
5. **Conflict:** log out. Register a password account with the email of a *second* Google
   account, log out, then click *Continue with Google* with that Google account. The page
   says that an account with this email already exists. The password account is unchanged.
6. **Password login:** log in with email and password as before.

## If the button does not appear

- `curl http://localhost:8000/api/v1/auth/providers` shows `{"google":null}`: the API did
  not get the two values. Check `.env` and start the API again.
- The browser console says *The given origin is not allowed for the given client ID*: the
  address of the page is missing in the Authorized JavaScript origins, or you opened
  `127.0.0.1`. A change in the Cloud Console can take a few minutes.
- The page says *Google sign-in could not be loaded*: a blocker or the network stops
  `https://accounts.google.com/gsi/client`.

## Not done yet

- **Production (Phase 10):** add the public address to the Authorized JavaScript origins.
  The page headers must allow Google: `script-src https://accounts.google.com/gsi/client`,
  `frame-src https://accounts.google.com/gsi/`, `connect-src https://accounts.google.com/gsi/`,
  `style-src https://accounts.google.com/gsi/style`, and
  `Cross-Origin-Opener-Policy: same-origin-allow-popups`.
- **Linking** a Google account to an existing password account.
