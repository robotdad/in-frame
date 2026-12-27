# In Frame

A quiet phone companion for Jellyfin. Find out who plays a character, see what else they're in, or catch a line you missed without touching the TV.

[Take the screenshot tour](https://robotdad.github.io/in-frame/) · [Quick start](#run-on-your-computer) · [Private hosting](deploy/README.md)

Open the app while something is playing. Choose a screen if several are active. **What did they say?** opens on the last 30 seconds of timed text subtitles. Scroll up or tap **Earlier** for two more minutes at a time. **Back to live** catches up without moving playback on the TV.

**Browse** searches actors, movies and series, even when nothing is playing. Recently opened searches stay in the current tab until cleared or reloaded.

Open a title for its description, genres and cast in library billing order. Tap a cast member for a short bio and photos alongside their roles. **Through the years** appears when the pictures span more than a decade. A shorter range appears under **From the library**. An episode still uses the episode year. In Review, choosing a person opens **About** below the selection so you can check them before confirming. Metadata and picture availability depend on the library and optional imports.

Optional supplemental credits and portrait references can come from Seerr. Imported image filenames allow the server to fetch missing portraits from TMDB. See [photo sources and privacy](DATA.md#profiles-and-photos). This product uses the TMDB API but is not endorsed or certified by TMDB.

**Review cast** opens on **Suggestions** when available. Switch to **Unidentified** for faces without a proposed actor or **Animation** for character reviews. Search narrows the counts across all three lists. Open a title to scroll through that category or tap a thumbnail to jump to a match. **Choose by photo** lets you compare the samples with the cast. Tap a picture, then **Confirm** to save. Closing the episode restores the filtered title list.

Use **Dismiss** for a false detection or a group that should stay unnamed. It leaves the shared queue immediately. For 30 seconds, **Undo** can restore it from the open title or the review list in the same tab. **Later** keeps a match pending.

**Approved** identifies a still from a confirmed group. **Auto match** marks a suggestion from the scanner. **Series** means the picture comes from another episode. **Jellyfin** identifies a general cast portrait. Available pictures depend on the review feed. Animated reviews use character and voice credits with manually approved character pictures when available. The app does not identify voices from audio.

## What you get

- **With Jellyfin alone** you can follow playback, see available credits, and read recent subtitles. Episode credits and additional series regulars appear separately. Some titles have incomplete metadata. Subtitle selection favors the active text track, then a full English or default text track. Image-only tracks and speech transcription aren't supported.
- **With a local index** you can search the library and explore filmographies. Guest appearances roll up to the series. The metadata pass never opens a video.
- **With optional imports** profiles can include short, attributed Wikipedia excerpts, other film and television roles, and reviewed portraits from the films themselves. Photos spanning more than ten release years appear together. Seerr links can be changed or disabled per browser. Requests happen in Seerr.
- **With reviewed scene data** the current cast reflects recent face matches for that exact media source. Just seen covers the preceding 30 seconds. Appearance times are estimates. Unprocessed titles and other cuts keep their regular cast list.
- **With [live timelines](DATA.md#live-timelines)** confident matches appear above the full cast. New matches and approvals are picked up on the next playback poll, even while paused. A full preview is optional.
- **With a [review feed](DATA.md#cast-review-feed)** open **Browse → Review cast** or choose a movie or series from search. Compare scene samples with a cast photo, change the actor, confirm, leave the group unnamed or come back later. Decisions are shared and saved immediately. Hosted review is available to owners or to the entire allowed network if you opt into login-free access.

In Frame sends no playback commands. The app works without models or a GPU. Automatic matches can be wrong. An offline producer supplies the timing and matching data.

## Run on your computer

Use Python 3.12 and a Jellyfin account with access to the titles and sessions you want to follow. This example uses a private directory outside the checkout. Run commands from the repository root.

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install uvicorn==0.54.0
mkdir -p "$HOME/.in-frame/data"
```

Create `~/.in-frame/observer.json` with owner-only read access. Supply your server's address, an authorized Jellyfin access token and the corresponding user ID in compact form.

```json
{
  "jellyfin": "http://127.0.0.1:8096",
  "user": "YOUR_32_CHARACTER_USER_ID",
  "token": "YOUR_SERVER_SIDE_TOKEN",
  "household": false
}
```

```sh
python credits.py scan
python hosted.py --local
```

Open [the local app](http://127.0.0.1:8764/). Run the scan again and restart the app to refresh the catalog. Override the defaults with `INFRAME_CONFIG` and `INFRAME_DATA`. On Windows use `.venv\Scripts\python.exe` and the same directory under your user profile.

Local mode binds to loopback and has no login. For phones, use [the private network installation](deploy/README.md). Every allowed viewer shares the observer's library view. Setting `household` to true exposes all sessions the observer can see, including device names, positions and recent dialogue, to all viewers. Only enable it for a trusted household.

## Optional data

The data directory can contain `settings.json` with `{"libraryName":"Our library","seerrUrl":""}`. A blank URL starts with Seerr links off. A browser's address override never directs server-side authentication. See [data and offline processing](DATA.md) for the scene format, role photos, external imports and privacy boundaries.

## Deployment and workers

See the [agent guide](AGENTS.md) for adapting the architecture to your own installation. The optional [persistent queue and worker client](WORKERS.md) prioritize live playback and new imports. On larger screens the app shows playback beside the cast and uses wider grids for browsing and review.

## Development

Run `python -m unittest discover` for offline tests. Use a separate test data directory. The UI is plain HTML, CSS and JavaScript. The server uses Python's standard library and Uvicorn. House Apps provides LAN login and signed source updates on supported hosts. The app has no Docker access.

## License and attribution

[MIT](LICENSE). The House Apps integration is adapted from [Peanut Gallery](https://github.com/robotdad/peanut-gallery/tree/485bf8cbc783f5546417b5526126df01e97ee762/deploy/house_apps). The license covers the code. Supply your own media, metadata and models under their respective terms. No media, profiles, face embeddings, credentials or model weights are bundled. Wikipedia excerpts link to the source revision and [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/). This independent project is unaffiliated with Jellyfin, Seerr or Wikimedia.
