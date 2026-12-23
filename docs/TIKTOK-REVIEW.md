# Asking TikTok to approve TwistClip

Until TikTok approves the app, a post straight to a profile only works for a **private** account and only
that person can see it. The TikTok inbox works without this.

There are two steps, both sent by the app's owner:

1. **App review**, on the app's Production page at <https://developers.tiktok.com/apps/>.
2. **The Direct Post audit**, at <https://developers.tiktok.com/application/content-posting-api>. This is the
   one that lifts the "only me" limit.

TikTok's rules: [app review](https://developers.tiktok.com/docs/en/app-review-guidelines) and
[content sharing](https://developers.tiktok.com/doc/content-sharing-guidelines).

## Know this before you send it

- TikTok turns down apps for private use, and tools that only post to the owner's own accounts. TwistClip
  has to be shown as what it is: a program anyone can download from twistclip.site.
- TikTok turns down apps that copy other people's videos from other platforms. TwistClip can open a link,
  so be open about it if asked. Film the demo with **a video you made yourself**.
- Every answer must match the app, the website and the privacy page.

## App details

| Field | Answer |
| --- | --- |
| Website | `https://twistclip.site` |
| Terms | `https://twistclip.site/terms` |
| Privacy | `https://twistclip.site/privacy` |
| Products | Login Kit (Desktop, `http://127.0.0.1:*/callback/tiktok/`) and Content Posting API with **Direct Post on** |
| Scopes | `user.info.basic`, `video.upload`, `video.publish` |

## How each product and scope is used

> TwistClip is a free Windows program for people who make videos. It turns a long video into short vertical
> clips with captions, on the person's own computer. When a clip is finished, the person can send it to
> their own TikTok account.
>
> Login Kit and user.info.basic: the person connects their TikTok account from the Social accounts page.
> We use the display name to show which account is connected.
>
> Content Posting API with video.upload: the person picks a finished clip and sends it to their TikTok
> inbox, where they edit and post it in the TikTok app.
>
> Content Posting API with video.publish: the person can instead post a finished clip to their profile.
> Before each post we call Query Creator Info and show the account's nickname, a preview of the video,
> the caption, and the privacy choices TikTok returns, with none chosen in advance. Comment, Duet and
> Stitch start turned off, and are greyed out if the account has them off. The person can disclose
> promotional and branded content and AI-generated content. TikTok's Music Usage Confirmation is shown,
> and the Branded Content Policy when it applies. Nothing is sent until the person presses Post.
>
> Videos go straight from the person's computer to TikTok. We do not add a watermark while posting, and we
> do not read the person's videos, messages or followers.

## The demo video

Up to 5 files of 50 MB each. Film the TwistClip window with the Sandbox app, in one go:

1. Open Social accounts and press **Connect TikTok**. Sign in and allow it, then show the account name on
   the page. Film this one-press way, because it is what everyone will use. It needs the Sandbox codes on
   the website first, see [TIKTOK-SIGN-IN.md](TIKTOK-SIGN-IN.md).
2. Press **Allow posting to my profile** and allow it.
3. Press **Post** under a finished clip and choose the TikTok account.
4. Choose **Straight to my profile**. Show the nickname, the preview, and that nothing is chosen yet.
5. Open "Promotes a brand, product or service" to show both choices, then turn it off again.
6. Choose **Only me**, write a caption, choose **Now** and press **Post**.
7. Wait for "Posted to your TikTok profile" and show the video on the TikTok profile.
8. Send another clip to **My TikTok inbox**, and show it arriving in the TikTok app.

Never show the Client key or secret in the video.
