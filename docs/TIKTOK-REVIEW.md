# Asking TikTok to approve TwistClip

Everything to paste is in the grey boxes. Only the owner of the TikTok app can send this.

There are two approvals, one after the other:

| | What it gives | Where |
| --- | --- | --- |
| 1. App review | **Everyone** can connect, and send clips to their TikTok inbox | <https://developers.tiktok.com/apps/> |
| 2. Direct Post audit | Posts straight to a profile can be **public** | <https://developers.tiktok.com/application/content-posting-api> |

Until step 1 passes, only accounts added under Sandbox settings can connect (up to 10). Until step 2
passes, a post straight to a profile needs a **private** account, and only that person can see it.

TikTok's FAQ says a review takes from several days to two weeks. It does not promise a yes.

## Before you start

- The newest TwistClip and website are published. TikTok compares the video with what is live.
- You can sign in at <https://developers.tiktok.com/>.
- You have a video **you made yourself**. Do not use a YouTube link in the demo: TikTok turns down apps
  that copy videos from other platforms.
- You have a TikTok account for the demo, added as a target user in the Sandbox, and set to private.

## Step 1. Prove the website is yours

1. Open <https://developers.tiktok.com/apps/> and choose TwistClip.
2. Switch from **Sandbox** to **Production** at the top.
3. Open **URL properties**, press **Verify properties** and choose **URL prefix**.
4. Paste this and verify it. It covers the website, terms and privacy pages:

```
https://twistclip.site/
```

TikTok's proof file is already on the website. If TikTok gives you a **new** file, that file has to be put
on the website first.

## Step 2. Fill in the app details

If TikTok offers to import the Sandbox settings into Production, do that first, then check each field.

**App icon**: upload [tiktok/app-icon-1024.png](tiktok/app-icon-1024.png).

**App name**

```
TwistClip
```

**Description**

```
Free Windows app that turns your long videos into short clips with captions and posts them to your TikTok.
```

**Terms of Service URL**

```
https://twistclip.site/terms
```

**Privacy Policy URL**

```
https://twistclip.site/privacy
```

**Platform**: tick **Desktop** only. **Website / Desktop URL**

```
https://twistclip.site
```

**Category**: the closest to photo and video.

## Step 3. Products and scopes

Add only these. TikTok turns down apps that ask for more than the video shows.

| Product | Setting |
| --- | --- |
| Login Kit | Desktop, with the redirect address below |
| Content Posting API | **Direct Post** turned on |

```
http://127.0.0.1:*/callback/tiktok/
```

Scopes: `user.info.basic`, `video.upload`, `video.publish`.

## Step 4. Explain how each product and scope is used

Paste this in the **App review** box. It fits the limit of 1,000 characters.

```
TwistClip is a free Windows app anyone can download from twistclip.site. It cuts a creator's own long video into short captioned clips on their computer.

Login Kit + user.info.basic: on Social profiles the user presses Continue with TikTok. We show their display name so they know which account is connected.

Content Posting API + video.upload: the user picks a finished clip and sends it to their TikTok inbox, then edits and posts it in TikTok.

Content Posting API + video.publish: if the user allows it, they can post a clip to their profile. We call Query Creator Info first and show the nickname, video preview, caption and TikTok's privacy options with none preselected. Comment, Duet and Stitch start off. Users can disclose promotional, branded and AI content. The Music Usage Confirmation is shown. Nothing is sent until they press Post.

Videos go straight from the user's computer to TikTok, without a TwistClip watermark. We do not read their videos, messages or followers.
```

## Step 5. Film the demo video

Record the screen with the **Sandbox** app, in one go if you can. MP4 or MOV, up to 5 files of 50 MB each.
Every product and scope has to be seen working. Before you record, sign in to TwistClip, export two clips
of your own video, and remove any logo or name from Brand style.

1. Show `twistclip.site` in the browser, then open TwistClip.
2. Open **Social profiles** and press **Continue with TikTok**. Sign in, allow it, and show your name on
   the page. *(Login Kit, user.info.basic)*
3. Press **Allow posting to my profile** and allow it.
4. Press **Post** under a finished clip and choose your TikTok account.
5. Choose **My TikTok inbox** and press **Post**. Show the message arriving in the TikTok app, and open
   the clip there. *(video.upload)*
6. Press **Post** under the other clip and choose **Straight to my profile**. Show your nickname, the
   preview, and that nothing is chosen yet.
7. Turn on **Promotes a brand, product or service**. Tick each choice to show the label it gives, then turn
   it off again.
8. Choose **Only me**, write a caption, set **When** to **Now** and press **Post**. *(video.publish)*
9. Wait for "Posted to your TikTok profile", then show the video on your TikTok profile.

Never show the Client key, the Client secret or your password.

## Step 6. Send it

Upload the video, press **Save**, then **Submit for review**. Watch your email, also the spam folder.
If TikTok asks for a test account or a change, answer from the same page.

## Why TikTok may say no

- **It opens video links.** TikTok turns down apps that copy other people's videos from other platforms.
  If they ask, tell the truth: TwistClip can open a link, the website says to use only videos you own or may
  use, and the person chooses every post.
- **It looks private.** Tools made only for the owner's own accounts are refused. That is why the video
  starts at the public website.
- **It looks unfinished**, or the video, website and form do not match.
- **The button.** TikTok wants its own button artwork. TwistClip uses TikTok's words and a one-colour logo.
  If they object, use the button from TikTok's design page.

A refusal comes with a reason. You can fix it and send it again.

## After app review says yes

1. In the TikTok app, open **Production** and copy the Client key and Client secret.
2. In the website's project on Vercel, open **Settings, Environment Variables**. Replace
   `TIKTOK_CLIENT_KEY` and `TIKTOK_CLIENT_SECRET`. Leave `TIKTOK_APPROVED` out for now.
3. Redeploy the website.
4. Connect TikTok in TwistClip again. Everyone who connected before has to do this once.
5. Ask for the [Direct Post audit](https://developers.tiktok.com/application/content-posting-api). It asks
   how many people will post and how often: give your honest estimate. The same video can be used.
6. When the audit passes, set `TIKTOK_APPROVED` to `yes` and redeploy.

TikTok's rules: [app review](https://developers.tiktok.com/docs/en/app-review-guidelines) and
[content sharing](https://developers.tiktok.com/doc/content-sharing-guidelines).
