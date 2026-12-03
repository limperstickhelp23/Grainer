# Grainer

Filtered XMLTV guide built from the `tvg-id`s in `playlist.m3u`.

**Guide URL:** `https://raw.githubusercontent.com/limperstickhelp23/Grainer/epg/epg.xml.gz`

- Rebuilds every 6 hours, and whenever `playlist.m3u`, `sources.txt` or `filter_epg.py` changes.
- Add guide sources to `sources.txt` (first source wins per channel).
- After each run, `missing_ids.txt` on the `epg` branch lists IDs no source matched.
