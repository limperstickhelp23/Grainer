"""iptv-org data: channel logos, alternative names, and grabber site lists.

Files are downloaded by the workflow into .cache/iptv-org/ (missing files are simply skipped):
  channels.json, logos.json, guides.json   from https://github.com/iptv-org/api (gh-pages)
  <site>.channels.xml                      from https://github.com/iptv-org/epg/tree/master/sites
"""
import json, os, re
import xml.etree.ElementTree as ET

import matching

CACHE = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".cache", "iptv-org")
COUNTRY = {"gb": "uk"}
# grabber sites to use, best first (fast, reliable, broad US/Canada/UK coverage)
SITES = ["tvtv.us", "tvpassport.com", "tvguide.com", "mytelly.co.uk"]
FORMAT_RANK = {"PNG": 0, "JPEG": 1, "WebP": 2, "SVG": 3, "GIF": 4}


def _load(name):
    path = os.path.join(CACHE, name)
    if not os.path.exists(path):
        return []
    with open(path, encoding="utf-8") as f:
        return json.load(f)


class IptvOrg:
    def __init__(self):
        channels = [c for c in _load("channels.json") if not c.get("closed") and not c.get("is_nsfw")]
        self.channels = {c["id"]: c for c in channels}
        self.available = bool(self.channels)
        self.by_key = {}
        for c in channels:
            country = COUNTRY.get((c.get("country") or "").lower(), (c.get("country") or "").lower()) or None
            for n in [c["name"]] + list(c.get("alt_names") or []):
                name, _ = matching.clean(n)
                k = matching._key(name)
                if len(k) >= 3:
                    self.by_key.setdefault(("s", k), {}).setdefault(c["id"], country)
        self.logos = {}
        for lg in _load("logos.json"):
            self.logos.setdefault(lg["channel"], []).append(lg)

    def find(self, entry):
        """iptv-org channel id for a playlist entry, or None if unknown/ambiguous."""
        country, keys = matching.playlist_keys(entry)
        for kind, key in sorted(keys, key=lambda k: matching.RANK[k[0]]):
            if kind != "s":
                continue
            hits = {cid for cid, c in self.by_key.get((kind, key), {}).items()
                    if not (country and c and country != c)}
            if len(hits) == 1:
                return hits.pop()
            if hits and country:
                same = {h for h in hits if self.by_key[(kind, key)][h] == country}
                if len(same) == 1:
                    return same.pop()
        return None

    def names(self, cid):
        c = self.channels.get(cid)
        return [c["name"]] + list(c.get("alt_names") or []) if c else []

    def country(self, cid):
        c = self.channels.get(cid) or {}
        cc = (c.get("country") or "").lower()
        return COUNTRY.get(cc, cc) or None

    def logo(self, cid):
        """Best logo: in use, main feed, PNG over SVG, not a white-on-transparent version, largest."""
        cands = [lg for lg in self.logos.get(cid, []) if lg.get("url")]
        if not cands:
            return None
        cands.sort(key=lambda lg: (not lg.get("in_use", True), lg.get("feed") is not None,
                                   "white" in (lg.get("tags") or []), FORMAT_RANK.get(lg.get("format"), 5),
                                   -(lg.get("width") or 0)))
        return cands[0]["url"]


def site_channels():
    """Channels the grabber can fetch: [(site, site_id, lang, name, xmltv_id)] from the site lists."""
    out = []
    for site in SITES:
        path = os.path.join(CACHE, f"{site}.channels.xml")
        if not os.path.exists(path):
            continue
        try:
            root = ET.parse(path).getroot()
        except ET.ParseError:
            continue
        for el in root.iter("channel"):
            if el.get("site_id"):
                out.append((site, el.get("site_id"), el.get("lang") or "en", (el.text or "").strip(),
                            el.get("xmltv_id") or ""))
    return out
