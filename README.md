# Grainer

Filtered XMLTV guide built from the `tvg-id`s in every playlist in the `channels/` folder.

**Guide URL:** `https://raw.githubusercontent.com/limperstickhelp23/Grainer/epg/epg.xml.gz`

## How it works
- Every `.m3u` / `.m3u8` file in `channels/` (subfolders included) is scanned. Add, remove or edit files there and the guide rebuilds automatically.
- Rebuilds every 6 hours, and on any change to `channels/`, `sources.txt`, `aliases.txt` or the scripts.
- `sources.txt` lists guide sources in priority order; the first one with listings for a channel wins.
- `aliases.txt` maps a guide's channel id onto the `tvg-id` your playlist uses.

## Adding a playlist
1. Open the `channels` folder on GitHub → **Add file** → **Upload files** → drop your `.m3u` / `.m3u8` → **Commit changes**.
2. That commit starts a build automatically (watch it under the **Actions** tab, ~2–3 min).
3. To rebuild without changing anything: **Actions** → **Build filtered EPG** → **Run workflow**.

## Name matching and your provider's guide
Playlists from an IPTV provider use the provider's own tvg-ids, which public guides don't have. For those,
the build matches channels by call sign (e.g. `(WTSP)`) or cleaned-up name (e.g. `CA (FR) Canal D SD (P)` -> `Canal D`).
Exact id matches always win; name matches are listed in `name_matches.txt` (fix a wrong one with `aliases.txt`).
Your provider's own guide fills whatever is still missing. Its link contains your login, so it is read from the
`PROVIDER_EPG_URL` repository secret, never from a file.

> Never upload a provider playlist with its stream links. Keep only the `#EXTINF` lines (stream lines can be
> `http://localhost`): the links contain your username and password and this repo is public.

## Skipping whole groups
List playlist group-titles in `skip_groups.txt` (one per line) to leave those channels out entirely.

## Adult filter
`adult_filter.txt` removes adult channels from the guide and from `fixed_playlists/`. Your files in `channels/`
are never edited. Add `block:` words to remove more, or `allow:` words to keep a channel that was caught by
mistake (e.g. `allow: adult swim`). What was removed is listed in `adult_removed.txt`.

## Logos
Each guide channel gets the first logo that actually loads, from:
1. your playlist's `tvg-logo`, 2. the guide source's own logo, 3. a name match in [tv-logo/tv-logos](https://github.com/tv-logo/tv-logos).
Logos are linked, not copied into this repo. To pick a logo yourself, add `tvg-id = URL` to `logo_overrides.txt`
(use the channel name for entries with no tvg-id); overrides always win.

## Outputs (on the `epg` branch)
| File | What it is |
|---|---|
| `epg.xml.gz` | The filtered guide |
| `logos_report.txt` | Playlist logos that are broken or missing, and the working replacement found |
| `fixed_playlists/` | Copies of your playlists with adult channels removed and broken/missing logos swapped for working ones |
| `name_matches.txt` | Channels matched by name or call sign, and ambiguous ones that were skipped |
| `adult_removed.txt` | Entries the adult filter removed, and the word that matched |
| `missing_ids.txt` | tvg-ids no source has listings for |
| `report.txt` | Per-source stats and close-match ids for missing channels |
| `all_ids.txt.gz` | Every channel id available from the sources (for writing aliases) |

> This repo is public. Keep only channel info in `channels/` — never real stream URLs, usernames or passwords.
