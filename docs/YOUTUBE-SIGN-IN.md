# One-press "Connect YouTube"

People press **Connect YouTube**, sign in with Google, and are done. They do not make Google codes of their own.

It works like [TikTok's](TIKTOK-SIGN-IN.md): the website keeps the secret at `/api/youtube/token`, adds it to
the sign-in, and stores nothing. Videos go straight from the person's computer to YouTube. Without the two
codes on the website, the button does not show and everyone uses their own Google codes.

## 1. Make the Google project

Use a **new** project at <https://console.cloud.google.com/>. A project whose user type is **Personal** only
works for its owner and can never be changed.

1. Turn on **YouTube Data API v3** for the project.
2. Set up the consent screen with user type **External**. Use the name TwistClip, home page
   `https://twistclip.site` and privacy policy `https://twistclip.site/privacy`.
3. Add these two scopes:
   - `https://www.googleapis.com/auth/youtube.upload`
   - `https://www.googleapis.com/auth/youtube.readonly`
4. Publish the app, so its status is **In production**. In **Testing**, every sign-in ends after 7 days.
5. Make an OAuth client of type **Desktop app**. Keep its Client ID and Client secret for the next step.

## 2. Put the codes on the website

In the website's project on Vercel, open **Settings, Environment Variables** and add:

| Name | Value |
| --- | --- |
| `YOUTUBE_CLIENT_ID` | the Client ID |
| `YOUTUBE_CLIENT_SECRET` | the Client secret |
| `YOUTUBE_APPROVED` | leave out until Google has verified the app, then `yes` |

Then redeploy the website. Never put the secret in TwistClip or in a chat.

## The limits

- **Before Google verifies the app:** people see a warning before they sign in, and at most **100 new people**
  can connect. That count is for the whole life of the project and cannot be reset.
- **Always:** the project gets **100 uploads a day, shared by everyone** who uses one press. It starts again at
  midnight Pacific time. More has to be asked for from YouTube.
- People who use their own Google codes have their own 100 a day.
- Posts can be public. Google ended the private-only rule for unverified projects on 2 November 2026.

Google's pages: [user types and limits](https://support.google.com/cloud/answer/15549945),
[verification](https://support.google.com/cloud/answer/13464321),
[uploads a day](https://developers.google.com/youtube/v3/determine_quota_cost),
[changes](https://developers.google.com/youtube/data/revision_history).

## 3. Ask Google to verify the app

This removes the warning and the 100-person limit. Before sending it:

- Prove you own `twistclip.site` in [Google Search Console](https://search.google.com/search-console), with an
  owner of the Google project.
- Check that the home page links to the same privacy page as the consent screen.
- Check that your contact email in the project is right. Google writes to it.

Why each scope is needed:

> TwistClip is a free Windows program that turns a long video into short clips on the person's own computer.
>
> youtube.upload: the person picks a finished clip, writes a title and description, chooses who can see it,
> and presses Post. TwistClip uploads that one video to their channel. Nothing is uploaded without that press.
>
> youtube.readonly: TwistClip reads the name of the connected channel once, to show which channel the person
> will post to. youtube.upload cannot read it. TwistClip does not read videos, comments or statistics.

The demo video, with everything in English:

1. Open Social profiles and press **Connect YouTube**.
2. Show the whole Google sign-in, with the name TwistClip and both permissions readable. Allow it.
3. Show the channel name on the page.
4. Press **Post** under a finished clip, choose the channel, choose who can see it, and press **Post**.
5. Show the video on the channel, then press **Disconnect**.

Never show the Client secret in the video. When Google has verified the app, set `YOUTUBE_APPROVED` to `yes`
and redeploy. That takes away the note about the warning.
