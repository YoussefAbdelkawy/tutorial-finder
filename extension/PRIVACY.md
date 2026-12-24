# Privacy

What the extension does with your data:

- **Sends:** the 11-character ids of the YouTube videos shown on the page (up to 30 at a time, each id
  asked about once per page visit) to the Tutorial Finder site (by default
  `https://tutorial-finder-black.vercel.app`, or the address you set in the options).
- **Does not send:** cookies or logins (requests use `credentials: "omit"`), your YouTube account, the page's
  text, titles, your searches, or the address of the page. No analytics, no tracking, no ads.
- **Stores:** one setting, the site address, in `chrome.storage.sync` (so Chrome syncs it between your
  devices). Nothing else is saved.
- **Reads:** the YouTube pages you open, to find video links. This is why it asks for access to
  `https://www.youtube.com/*`. It asks for the Tutorial Finder site only to call it.
- **Remote code:** none. All the code is in this folder and runs from the extension.

Like any web request, the site can see your IP address and which ids were asked about. Tutorial Finder's own code does
not save who asked (it only counts requests per address in memory, to limit abuse), but its host may keep
ordinary access logs.
