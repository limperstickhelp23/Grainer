# Grainer

Filtered XMLTV guide built from the `tvg-id`s in every playlist in the `channels/` folder.

**Guide URL:** `https://raw.githubusercontent.com/limperstickhelp23/Grainer/epg/epg.xml.gz`

## How it works
- Every `.m3u` / `.m3u8` file in `channels/` (subfolders included) is scanned. Add, remove or edit files there and the guide rebuilds automatically.
- Rebuilds every 6 hours, and on any change to `channels/`, `sources.txt`, `aliases.txt` or the scripts.
- `sources.txt` lists guide sources in priority order; the first one with listings for a channel wins.
- `aliases.txt` maps a guide's channel id onto the `tvg-id` your playlist uses.

## Logos
Each guide channel gets the first logo that actually loads, from:
1. your playlist's `tvg-logo`, 2. the guide source's own logo, 3. a name match in [tv-logo/tv-logos](https://github.com/tv-logo/tv-logos).
Logos are linked, not copied into this repo.

## Outputs (on the `epg` branch)
| File | What it is |
|---|---|
| `epg.xml.gz` | The filtered guide |
| `logos_report.txt` | Playlist logos that are broken or missing, and the working replacement found |
| `fixed_playlists/` | Copies of your playlists with broken/missing logos swapped for working ones |
| `missing_ids.txt` | tvg-ids no source has listings for |
| `report.txt` | Per-source stats and close-match ids for missing channels |
| `all_ids.txt.gz` | Every channel id available from the sources (for writing aliases) |

> This repo is public. Keep only channel info in `channels/` — never real stream URLs, usernames or passwords.
