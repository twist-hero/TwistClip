# TwistClip privacy policy

Last updated: 24 December 2026

TwistClip runs on your own computer. The people who make TwistClip cannot see your videos,
projects or keys. They see your name and email address only if you choose to make a TwistClip account.

## What is stored, and where

Your projects, videos, captions, settings and sign-ins are stored in the TwistClip data folder on your
computer. On Windows, keys and sign-ins are encrypted for your Windows account.

## Your TwistClip account

An account is optional, and everything in TwistClip works without one. When you sign in with Google on
twistclip.site, these are saved: your name, your email address, the address of your Google profile
picture, an account number, and the days you joined and last signed in.

They are used to run your account and to let the maker of TwistClip see who uses the app and how many
people do. They are not sold, and not used for advertising. An account does not send your videos,
projects or keys anywhere.

The accounts are kept in Firebase Authentication, a Google service that runs in the United States. To
stop abuse, it also keeps your internet address for a few weeks and which browser you used. The
[Firebase privacy page](https://firebase.google.com/support/privacy) says more. Your sign-in is also
kept in your browser until you sign out. The app keeps your name and email address on your computer,
until you press **Sign out** on its Account page.

You can delete your account at <https://twistclip.site/account>. It leaves the list of users at once, and
Google removes it from its systems and backups within 180 days.

## Your phone

If you turn on phone access, a phone you connected with the code can see your projects and videos over
your home network. They go straight from your computer to the phone, not through the internet or us.

This home connection is not encrypted, so use it only on a network you trust.

If you turn on away access, phones you added can do the same over the internet. The connection runs through
Tailscale, a separate service with its own account and privacy policy. It is encrypted between the phone and
your computer, so Tailscale cannot see your videos. We receive nothing. Your password is stored only on your
computer, as a hash that cannot be read back.

For both, TwistClip keeps the type of phone, when it was connected and when it was last used. You can
remove a phone at any time.

## What is sent to other services

Something is sent only when you use the feature that needs it:

- **Your AIs that listen** (Pollinations, Groq, Cloudflare, Deepgram, OpenRouter or Cohere): the sound of a
  video, to write the captions. It goes only to services you added a key for and let listen. Groq may
  listen as soon as it has a key. The others wait until you turn them on, also when their key is already
  saved for writing or drawing. When one fails, the parts of the sound that are left go to the next one.
  With speech installed on this computer and no such service turned on, the sound is not sent anywhere.
- **Your AI models** (OpenRouter, Claude, Google Gemini, Groq, Mistral, Cohere, NVIDIA or Kenari): text
  from a video, to choose moments and write titles, and the topic of a faceless video, to write its
  story. It goes only to services you added a key for and that are on your list. When one fails, the
  same text goes to the next one on the list.
- **Your picture AIs** (Pollinations, Cloudflare, Hugging Face, OpenRouter, Google Gemini, OpenAI or
  NVIDIA): the description of each picture of a faceless video, to draw it. It goes only to services you
  added a key for and let draw. When one fails, the same description goes to the next one.
- **Pollinations**: also your topic and text, to write the story and speak the voice, when you add a
  Pollinations key.
- **TikTok or YouTube**: the video you choose to send, and the text you wrote where the service
  accepts it.
- **GitHub and software download sites**: a request to look for updates or to get parts TwistClip needs.
- **twistclip.site**: a request to see whether TikTok and YouTube sign-in are available, when you open
  the Social profiles page, or whether accounts are, when you open the Account page, and the sign-in
  itself, as described on this page.

Each service handles what it receives under its own privacy policy.

## TikTok

When you connect TikTok, TwistClip receives your display name, your TikTok ID for this app, and a
sign-in token. The name is shown in the app. The token is used only to send the videos you choose to
your TikTok inbox or, if you allow it, straight to your profile. Before a post to your profile,
TwistClip also asks TikTok for your username and the posting choices your account has, such as who can
see a video, to show them on the posting screen. They are not saved. TwistClip does not read your
videos, messages or followers.

If you press **Connect TikTok** without using your own TikTok app, the sign-in passes through
twistclip.site, because TikTok requires a secret code that cannot be inside a public program. The site
passes the sign-in code or token to TikTok and hands the answer back to your computer. It does this when
you connect, when the sign-in is renewed and when you disconnect. It does not store or log your codes,
tokens or TikTok details. Your videos never pass through it: they go straight from your computer to
TikTok. The site is hosted by Vercel, which may keep short technical records of requests, such as an
internet address and the time.

## YouTube

When you connect YouTube, TwistClip receives your channel's name and a sign-in token. The token is used
only to show that name and to upload the videos you choose. TwistClip uses YouTube's services, so the
[YouTube terms](https://www.youtube.com/t/terms) and the
[Google privacy policy](https://policies.google.com/privacy) apply.

If you press **Connect YouTube** without using your own Google codes, the sign-in passes through
twistclip.site when you connect and when it is renewed, in the same way as for TikTok. The site does not
store or log your codes, tokens or YouTube details. Your videos go straight from your computer to YouTube.

TwistClip's use and transfer of information received from Google APIs follows the
[Google API Services User Data Policy](https://developers.google.com/terms/api-services-user-data-policy),
including the Limited Use requirements.

TwistClip does not sell or share data from TikTok or YouTube, and does not use it for advertising.

## Removing your data

- Press **Disconnect** on the Social profiles page to end a sign-in and remove it from your computer.
- You can also remove access in TikTok's app settings, or at
  [Google account connections](https://myaccount.google.com/connections).
- Delete your TwistClip account at <https://twistclip.site/account>, and press **Sign out** on the Account
  page in the app.
- Delete projects in the app, or delete the TwistClip data folder to remove everything.

## Questions

Open an issue at <https://github.com/twist-hero/TwistClip/issues>. Issues are public, so do not post
keys or personal details there.
