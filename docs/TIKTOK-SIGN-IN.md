# One-press "Connect TikTok"

People press **Connect TikTok**, sign in, and are done. They do not make a TikTok app of their own.

TikTok wants the app's Client secret with every sign-in. TwistClip is public, so the secret cannot be in
it. The website keeps the secret and adds it:

1. TwistClip asks `https://twistclip.site/api/tiktok` whether this is available and gets the Client key.
2. TikTok's sign-in page sends the person back to TwistClip on their own computer with a one-time code.
3. TwistClip sends that code to `/api/tiktok/token`. The website adds the secret, asks TikTok, and hands
   the answer back. It stores nothing.
4. Videos go straight from the person's computer to TikTok.

Without the two codes on the website, the button does not show and everyone uses their own TikTok app.

## Turning it on

In the website's project on Vercel, open **Settings, Environment Variables** and add:

| Name | Value |
| --- | --- |
| `TIKTOK_CLIENT_KEY` | the Client key from the TikTok app |
| `TIKTOK_CLIENT_SECRET` | the Client secret from the same place |
| `TIKTOK_APPROVED` | leave out until TikTok approves the app, then `yes` |

Then redeploy the website. Use the **Sandbox** codes while testing: only the accounts added under
Sandbox settings can sign in (up to 10), and TwistClip says so. After TikTok approves the app, replace
both codes with the **Production** ones and set `TIKTOK_APPROVED` to `yes`. People who signed in with
the Sandbox codes then have to connect again.

## Asking TikTok to approve the app

TikTok's rules are at <https://developers.tiktok.com/docs/en/app-review-guidelines>. In short:

- Website: `https://twistclip.site`. Terms: `https://twistclip.site/terms`. Privacy: `https://twistclip.site/privacy`.
- Products: Login Kit (Desktop, `http://127.0.0.1:*/callback/tiktok/`) and Content Posting API with
  **Direct Post off**.
- Scopes: only `user.info.basic` and `video.upload`.
- A video of the whole flow in TwistClip, filmed with the Sandbox: open Social accounts, press Connect
  TikTok, sign in, see the account name, send a finished clip, open the TikTok inbox and post it.
