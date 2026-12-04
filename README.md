# Reel Notes

Send it an Instagram reel (paste the link or upload the video) and it gives you clean, concise notes:
what was said, what was shown on screen, the caption, and a list of every link, tool, book or resource mentioned.

## How it works

1. **Fetch** the reel with `yt-dlp` (or use the uploaded file) and grab the caption.
2. **Gemini watches it:** the video is sent to Google's Gemini (free tier), which watches the frames *and* listens
   to the audio in one go. It returns the transcript, notes, steps, links & resources (tagged audio / on screen /
   caption), on-screen text, a **folder** (Recipe, Decoration, Tech, Fitness, or a new one), and the 1–4 moments
   worth keeping as pictures.
3. **Pictures:** `ffmpeg` grabs those exact moments from the video as JPEGs; the first becomes the thumbnail.
4. Everything is saved to Supabase.

The look is the **Pastel Kitsune Spirit Card** theme (sage-jade and dusty rose sunburst poster, cream paper, cocoa-plum
linework; Cormorant Garamond, Quicksand and Noto Serif JP fonts). On a computer it shows inside a phone frame;
on your phone it fills the screen. You can also add your own photos to any reel, set a profile picture,
and fill in three bio rows (link, current focus, location) on the profile.

The app has three screens: **folders** (home), a **reel page** (notes, steps, links, pictures, link back to
Instagram, move to another folder) and your **profile** (@username linking to Instagram, all reels newest first).

## Keys you need

| Setting | What it's for | Where to get it |
|---|---|---|
| `GEMINI_API_KEY` | Gemini, watches the reel and writes the notes (free) | aistudio.google.com → **Get API key** |
| `SUPABASE_URL` | Where your reels are stored | Supabase → Project Settings → API (Project URL) |
| `SUPABASE_SERVICE_KEY` | Lets the server read/write your reels | Supabase → Project Settings → API keys → **secret** key (or legacy `service_role`) |
| `APP_PASSWORD` | Stops strangers using your deployed app | Make one up |
| `INSTAGRAM_COOKIES` | Optional, helps when Instagram blocks link downloads | See below |

**About Gemini's free tier:** it costs nothing, but Google limits how many requests you can make per minute and per
day (see your limits at aistudio.google.com/rate-limit). If you hit the limit the app says so; wait and try again.
On the free tier Google may use what you send to improve its products, and people may review it, so don't send
private videos. `GEMINI_MODEL` picks the model (default `gemini-3.8-flash`, falling back to `gemini-3.5-flash-lite`).

## Set up Supabase (free, ~3 minutes)

1. Create a free account at supabase.com and a **New project** (any name, pick a region near you).
2. Open **SQL Editor → New query**, paste the contents of `supabase_setup.sql`, and press **Run**.
3. Copy the Project URL and the secret key (see table above) for the Render step.

Keep the secret key private: it only goes into Render's environment settings, never into the page.

## Deploy on Render

1. Put this folder in a GitHub repo.
2. In Render: **New → Blueprint**, pick the repo. It reads `render.yaml` and builds the Dockerfile.
3. Fill in the environment variables it asks for (table above) and deploy.
4. Open the `.onrender.com` URL, enter your password once, and paste reel links. For your phone, see below.

The free plan sleeps after 15 idle minutes, so the first reel after a break takes about a minute longer.
Your reels live in Supabase, so they survive restarts and redeploys.

## Use it from your iPhone

**Add it to your home screen:** open your app URL in Safari → Share → **Add to Home Screen**. It opens full-screen like an app.

**Send reels straight from Instagram (one-time Shortcut setup, ~1 minute):**

1. Open the **Shortcuts** app → **+** to make a new shortcut, name it **Reel Notes**.
2. Tap the **ⓘ** (details) button → turn on **Show in Share Sheet**. Under "Share Sheet Types" keep only **URLs** and **Text**.
3. Add the action **URL Encode** (input: *Shortcut Input*).
4. Add the action **URL** and type `https://YOUR-APP.onrender.com/?url=` then insert the **URL Encoded Text** variable right after `=`.
5. Add the action **Open URLs**.
6. In Instagram, on any reel tap **Share (paper plane) → Share to… / More** → **Reel Notes**. Safari opens and starts processing right away.

The first time, Safari asks for your app password once and remembers it.

You can also just tap **Copy link** in Instagram, open Reel Notes and hit **Paste**, or upload a saved reel from Photos.
If you close the app while a reel is processing, it picks the result back up when you reopen it.

## If a link fails

Instagram often blocks anonymous downloads from cloud servers. Two fixes:

- **Upload the video instead.** Save the reel to your phone/computer and drop the file in. Paste the
  caption in the optional box so it's included.
- **Give it your Instagram cookies.** Install a "Get cookies.txt LOCALLY" browser extension, log in to
  instagram.com, export cookies for instagram.com, and paste the whole file's contents into the
  `INSTAGRAM_COOKIES` environment variable. Cookies expire after a while; re-export if links start failing.
  Use a secondary account if you'd rather not risk your main one.

## Run locally

```bash
pip install -r requirements.txt
export GEMINI_API_KEY=...
python app.py                            # open http://localhost:8000
```

Without Supabase settings it saves to a local `data/` folder. Locally you can set `COOKIES_FROM_BROWSER=chrome`
(or safari / firefox) instead of pasting cookies.

## Other settings

`GEMINI_MODEL` (comma-separated list, tried in order), `MAX_UPLOAD_MB` (200).
