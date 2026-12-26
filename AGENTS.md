# Helping an operator deploy In Frame

Start with [README](README.md), [data contracts](DATA.md) and the [worker guide](WORKERS.md). Inspect the installed version and private configuration **locations** before suggesting a change. Respect local instructions. Never copy secrets, library exports, logs, images, model files or machine inventories into Git or issues.

## Find the smallest useful setup

- Ask which devices need access, whether the operator wants one user's playback or shared household sessions, and who may see dialogue and approve matches. Keep local mode on loopback. Any household option changes who can see private viewing activity.
- Find the always-on app host, Jellyfin address reachable from that host, existing reverse proxy and identity boundary. Ask who manages them. Check storage ownership, backups, update channel and how to restore the previous release. Avoid assuming a particular NAS, LAN or container runtime.
- Start with playback and text subtitles. Add the catalog for Browse. Discuss external metadata providers and what leaves the network before enabling them. Seerr and scene recognition are optional.
- For scene recognition, find out which hosts may read the media, where models are licensed to run, when compute is idle and what should interrupt it. Measure a single representative episode before recommending concurrency. Ask about bandwidth, other users and temporary storage. Keep an operator-specific runbook outside the checkout.

## Follow the boundaries

| Area | Entry points | Checks |
| --- | --- | --- |
| Server and phone UI | `hosted.py`, `core.py`, `index.html`, `subtitles.py` | Multiple screens, pause, seek, empty library, phone and desktop |
| Metadata | `credits.py`, `enrich.py`, `filmography.py` | Preserve billing order, episode guests, provider identity and local-only operation |
| App-owned queue | `scenes.py`, `worker.py`, [worker protocol](WORKERS.md) | Order, worker loss, lease ownership, source identity and restart |
| Offline analysis | `episode.py`, `scan.py`, `groups.py`, `build.py` | Verify codec, duration, proportions and provider on a private test cut |
| Results and approvals | `reviews.py`, `scenes.py`, [data contracts](DATA.md) | One authoritative writer, stable group references and atomic imports |

The browser never needs Jellyfin or worker credentials. Keep the app data mount read-only on hosted installs. Keep the writable state volume private and back it up, including the SQLite database with its journal or a consistent SQLite backup. Keep raw media and face vectors away from the web service. Preserve manual decisions across updates.

## Verify before rollout

Use a disposable data root and run `python -m unittest discover`. Check user-visible changes on a narrow phone and a desktop. For hosted deployments follow [deployment instructions](deploy/README.md). House Apps is one integration for supported hosts. Other installations need their own trusted proxy, service manager and update procedure. The signed app bundle has an exact allowlist. Host configuration, worker programs and imports have separate upgrade paths. Verify the running build, playback, review access and decision count after an update. Document gaps, failed checks and rollback steps for the operator.
