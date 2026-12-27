# Data and offline processing

Keep the data directory private. It belongs to one Jellyfin installation. The phone can see library names, titles and credits. It never receives the observer credential, raw session IDs, source paths, face vectors or work files.

## Metadata first

Run `python credits.py scan` with the same observer configuration as the app. It pages through movies, series and episodes, discards unrelated fields and replaces `credits/index.json` after a successful scan. A receipt in `credits/scan.json` reports times, counts and missing metadata. Restart the app to load the new snapshot. The app queries Jellyfin for a newly playing title if no local cast is available. Search reflects the last scan.

Each index key is a Jellyfin item ID. The compact record contains title, year, kind, TMDB ID, optional parent series ID, season and episode, and a cast dictionary keyed by person ID. A cast value is a pair of strings containing the name and role. Episode views show additional series credits separately. An actor profile groups TV appearances by series. Movie and TV IDs have separate namespaces.

### Profiles and photos

Browse preserves cast insertion order. Put the principal credits first. Series credits precede unique episode guests. When a person or title is opened, the server can request the corresponding Jellyfin overview, genres and runtime. The observer credential stays on the server. Missing fields are optional.

A trusted importer may append missing movie credits and supply a per-item `fallback` map keyed by person ID. Each record has a numeric string `provider` for the TMDB person and optional `bio`, `cached` (a separate 32-character hex portrait key) and `image` (a TMDB profile filename). The app prefers stored pictures and otherwise tries Jellyfin. Including an image filename opts into a server-side request to the fixed TMDB image host when local images and Jellyfin are unavailable. Omit it for a fully local image library. The request contains no Jellyfin credentials or scene samples. Do not promote aggregated TV guest credits to series regulars.

An optional top-level `gallery` array in the review feed links dated images to profiles. Each entry supplies `person`, `item`, `src` and `method`. For `approved` and `auto`, the sample path must belong to the item. For `curated`, use a dedicated `references/KEY.jpg`. Publish the images before the feed. Keep pending groups out. The same access rules as Review apply. For television use the episode ID and episode year.

After preparing at least one timeline, run `python credits.py profiles` to look up reviewed actors. This sends their names to English Wikipedia. Matched short excerpts are saved with article titles and revision links in `credits/profiles.json`. The app credits contributors and links to the license. Uncertain matches are skipped. Imports stop contacting Wikipedia on rate limiting.

For combined film and TV credits, optionally supply `seerr` (your trusted HTTPS origin) and `seerrKey` (your own API key) in the **offline importer's** observer file. The import queries Seerr by person ID or name. Keep these credentials off the phone and omit them from the hosted observer. The phone's Seerr link preference is independent. External credits and availability are snapshots, and name matches can be wrong. Check your provider's terms before redistributing data. Back up the previous file to force a full refresh.

To add another reviewed role photo, put a square JPEG in `credits/portraits/PERSON-ITEM.jpg` using the two compact Jellyfin IDs. Add a record to `credits/portraits.json` under `approved`, an array of objects with `person`, `item` and `reviewed` (your source reference). The comparison strip uses release years. It doesn't estimate anyone's age.

## Optional scene timelines

Use an isolated worker with authorized source video and locally supplied models. Keep the original unchanged. The phone server needs neither the source movie nor the models. All commands below assume a fresh private working data directory and a unique title key such as `example`. Keep previous runs before rebuilding. The analysis stores sensitive biometric features. Restrict access and delete private intermediates when no longer needed.

1. Install FFmpeg, NumPy, OpenCV and ONNX Runtime for the worker. Set `INFRAME_MODELS` to a directory with compatible `yoloface_8n.onnx` and `arcface_w600k_r50.onnx` files. Review their licenses separately. For GPU work use the GPU build of ONNX Runtime, its matching CUDA libraries and FFmpeg with NVDEC. The CPU option uses the CPU runtime and software decode.
2. Run `python episode.py /path/to/video "$INFRAME_DATA/example" --cpu --software --frames`. For accelerated processing omit the two CPU flags and specify `--codec hevc`, `h264` or `av1`. The worker samples every two seconds. Without `--frames` it writes analysis for later review only. Record the source size, duration and media source ID from Jellyfin. Compare the receipt to the actual cut. The current frame export assumes 16:9.
3. Create `example-catalog.json` with the exact Jellyfin item and media source IDs and its actor credits. Create `example/scan.json` with `bytes` from the actual source and `frames` from the receipt. Use the following shapes with real values.

```json
{"id":"ITEM","name":"Example","year":2024,"seconds":120,"sources":[{"Id":"SOURCE","Size":12345}],"cast":[{"Id":"PERSON","Name":"Example Performer","Role":"Alex"}]}
```

4. Run `python groups.py example`. Inspect the private contact sheet and frames. Grouping uses a pairwise similarity matrix and can be memory-intensive on long titles. Verify each identity against the credits. Leave uncertain groups unassigned. Write `example/reviewed.json` with labels by group, optional portrait ranks, and odd-second preview positions that have confirmed hits.

```json
{"labels":{"0":"Example Performer"},"photos":{"0":0},"picks":[15,31]}
```

5. Run `python build.py example`. Check `example/movie.json` against the cut, verify every pick and inspect the portraits. Register it in `library.json` only after review, for example `{"schema":1,"titles":[{"key":"example","name":"Example","year":2024}]}`. Each entry needs a unique lowercase key with only letters, digits, underscore or hyphen. Keep one source per timeline. Rebuild when a cut changes.
6. Publish privately to the service data directory only the manifest, catalogs, approved metadata, `movie.json`, `faceN.jpg` and the numbered JPEGs under each title's `frames/`. Keep vectors, raw inputs, model files, logs, review sheets and test clips on the worker. Restart and test a preview before enabling live use.

The match window covers the previous four seconds. Just seen covers the preceding 30 seconds. These are face matches, not scene boundaries. Profiles, photos in a scene, obscured faces and rapid cuts can lead to missing or incorrect matches.

When refreshing credits on a running host, atomically replace `credits/index.json` last. In Frame checks for a new snapshot every five seconds during playback polling or search. An unreadable snapshot leaves the previous directory in service.

## Live timelines

A compact live timeline can be used without rendering stills or rebuilding a preview. A trusted matcher supplies `jobs/matching/scenes/ITEM.json` in the external data root and a matching cast index. Replace each file atomically. See [the test fixture](test_scenes.py). The first version uses

- `schema` set to 1 and `source` containing `item` (32 lowercase hex digits), `source` (Jellyfin media source ID), `seconds` and byte `size`.
- `sha256` as the full lowercase source file digest verified by the producer. Preserve the grouping for this exact cut.
- `auto` mapping confident group numbers to credited person IDs, `review` listing flagged group numbers, and `times` mapping each group to its sorted, unique sample seconds. Group numbers are decimal strings. Omit unknown groups and all vectors.

Use the corresponding review feed below for decisions. The service reads only the active cuts. Each poll joins approved groups by item, digest and group. It ignores pending, unnamed and uncredited groups. An exact source ID and a playback position are required. If provided, a conflicting size or a duration difference over three seconds suppresses the match. Jellyfin playback does not rehash the movie. Reconcile or remove the old timeline when a library file is replaced.

The latest appearance per actor determines the current or recent row. Full credits remain available. Optional cast photos use `jobs/matching/references/PERSON.jpg`. The four-second and thirty-second windows apply to sample timestamps. Reviewed previews take precedence on their registered cut and keep their separately curated labels.

## Cast review feed

Review is optional. A separate offline matcher must supply a private `jobs/matching/queue-feed.json` beneath the data root. The bundled analysis commands do not produce this feed. Use a trusted producer, transfer only the feed and its referenced JPEGs and replace the feed atomically after the images arrive. Keep identifiers, samples and decisions out of Git and release bundles.

The top-level object has a `titles` array in display order. Each title contains

- `key` as a 32-character lowercase hexadecimal item ID, `title` and `detail` as display text, and `item` as the first 20 hex digits of SHA-256 of the movie or parent series ID in UTF-8.
- `cast` mapping lowercase 32-digit hex person IDs to names and `portraits` listing IDs with available `references/PERSON.jpg` files.
- An optional `roles` object maps those person IDs to character names. Prefer each episode's role and fall back to the series when absent. Preserve multiple roles for the same actor.
- Optional `looks` maps a credited person ID to a still from the movie or episode. Each entry has a source group `ref` in the format below, a matching `src` such as `samples/ITEM/GROUP-INDEX.jpg`, and a `method` of `approved` or `auto`. The trusted producer must verify the source digest, group, credited person and decision. Exclude pending and skipped groups. Use another episode only for the same series, person and role. Supply only manually approved, unambiguous character examples for animation. The client labels the source and falls back to a Jellyfin portrait for live action when available. No image makes a decision.
- Set `animation` to true for character reviews. Omit actor suggestions and portraits. Use review-only groups on the live timeline with the same flag. The player also checks the episode and series animation flags from the credits index. It ignores automatic assignments for these titles. A confirmation associates that visual group with a credited performer for this cut. It does not establish which character is speaking.
- `cards` containing only flagged groups. Each has `ref` formatted as `ITEM/SOURCE_SHA256/GROUP` with a lowercase hex digest and decimal group, suggested `person` or null, numeric `count`, a list of short `reasons` and `pics`. Each picture has a time in seconds in `time` and a relative `src` like `samples/ITEM/GROUP-INDEX.jpg` or an empty string. Use two examples and optionally a second pair showing a simultaneous conflict. See [the fixture](test_reviews.py).

In local mode the matching folder is writable by default. Set `INFRAME_DECISIONS` to an existing private writable directory to separate decisions from a read-only feed. The hosted installer uses a dedicated volume. The app serializes saves in `decisions.json` mapping each reference to a selected person ID or `skip`. The first decision wins. **Later** leaves no record. Back up decisions and preserve the source and grouping that produced each reference. Never reuse a reference for a new clustering. Live timelines use decisions immediately. The app does not transfer them to a worker or rebuild curated previews.

**Dismiss** reserves the exact group in `dismissals.json` in the same private directory. The app hides it across screens immediately. Only the matching request token can undo that reservation within 30 seconds. The app watcher commits expired reservations as `skip` on its next pass, including after restart. This keeps finalized decisions append-only for existing sync tools. Back up both files together. When rolling back to an earlier version, allow outstanding reservations to finalize before stopping the app.
