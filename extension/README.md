# Tutorial Finder: why this video (Chrome extension)

Adds one small line under a YouTube video's title when Tutorial Finder already knows who recommended it:

> ✓ Recommended by 29 people on 1 site

If people warned against the video, a second line starts with "Warning:". Hover the line (or use a screen
reader) to see the best quote and who said it. Videos Tutorial Finder has never seen get nothing. The
extension only reads results that searches on the site already saved, so on most videos you will see
nothing until the topic has been searched on the site.

Works on the home page, search results and the "related videos" list on watch pages. Shorts are ignored.

## Install it (Windows, Chrome or Edge)

1. Download or clone this repository, so you have the `extension` folder.
2. Open Chrome and go to `chrome://extensions` (in Edge: `edge://extensions`).
3. Turn on **Developer mode** (top right).
4. Click **Load unpacked** and pick the `extension` folder (the one with `manifest.json`).
5. Open YouTube and search for something Tutorial Finder has seen, like "how to undo a git commit".

After you change a file, press the reload arrow on the extension's card, then reload the YouTube tab.

## Use another site (for example your own copy)

Open the extension's **Details > Extension options** and type the address of your Tutorial Finder
(https only; the address is stored with Chrome sync). The site must allow `https://www.youtube.com`
to read `/api/why` (this repository's server does). Press **Use the default** to go back.

## What it sends

Only the 11-character ids of the videos on the page, to the Tutorial Finder site, with no cookies. See
[PRIVACY.md](PRIVACY.md).

## Files

- `manifest.json`: Manifest V3, permissions `storage` and two hosts: YouTube and the default site.
- `lib.js`: the logic with no browser needed (finding ids, batching, writing the line). Tested in
  `backend/tests/test_extension.py`.
- `content.js`, `content.css`: find the videos on the page and add the line.
- `options.html`, `options.js`: the site setting.

Not published to the Chrome Web Store.
