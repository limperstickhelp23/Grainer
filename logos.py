"""Pick a working logo for every guide channel and report broken playlist logos.

Logo candidates, in order:
  1. the logo your playlist gives the channel (tvg-logo)
  2. the logo the guide source gives it (<icon src>)
  3. a match by channel name in the tv-logo/tv-logos collection on GitHub
Every URL is checked; the first one that actually returns an image is used.
Nothing is downloaded into the repo - the guide just links to the working URL.
"""
import json, os, re, urllib.request
from concurrent.futures import ThreadPoolExecutor

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131 Safari/537.36"
TV_LOGOS_TREE = "https://api.github.com/repos/tv-logo/tv-logos/git/trees/main?recursive=1"
TV_LOGOS_RAW = "https://raw.githubusercontent.com/tv-logo/tv-logos/main/"

COUNTRY_DIRS = {
    "us": "united-states", "ca": "canada", "uk": "united-kingdom", "fr": "france", "de": "germany",
    "it": "italy", "es": "spain", "au": "australia", "nz": "new-zealand", "jp": "japan", "cn": "china",
    "in": "india", "hk": "hong-kong", "sg": "singapore", "pl": "poland", "pt": "portugal", "tr": "turkey",
    "ru": "russia", "qa": "qatar", "mx": "mexico", "br": "brazil", "nl": "netherlands", "eu": "international",
}
NOISE = {"hd", "uhd", "4k", "8k", "sd", "hdr", "tv", "channel", "network", "the"}


def _ok_image(url, timeout=12):
    """True if url returns something that looks like an image."""
    try:
        req = urllib.request.Request(url, headers={"User-Agent": UA, "Range": "bytes=0-2047"})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            if r.status >= 400:
                return False
            ctype = (r.headers.get("Content-Type") or "").lower()
            head = r.read(2048)
    except Exception:
        return False
    if ctype.startswith("image/"):
        return True
    sniff = head.lstrip()[:512].lower()
    return (head[:8] == b"\x89PNG\r\n\x1a\n" or head[:3] == b"\xff\xd8\xff" or head[:4] in (b"GIF8", b"RIFF")
            or sniff.startswith(b"<svg") or (sniff.startswith(b"<?xml") and b"<svg" in sniff))


def check_urls(urls):
    urls = sorted({u for u in urls if u and u.startswith(("http://", "https://"))})
    with ThreadPoolExecutor(max_workers=32) as ex:
        return dict(zip(urls, ex.map(_ok_image, urls)))


def _key(text):
    t = text.lower().replace("+", " plus ").replace("&", " and ").replace("'", "").replace("’", "")
    words = [w for w in re.split(r"[^a-z0-9]+", t) if w and w not in NOISE]
    return "".join(words)


def _country(name):
    """'Sky Sports F1 UK' -> ('Sky Sports F1', 'uk')."""
    m = re.match(r"^(.*?)\s+([A-Z]{2})$", name.strip())
    if m and m.group(2).lower() in COUNTRY_DIRS:
        return m.group(1), m.group(2).lower()
    return name, "us"


def load_tv_logos():
    """Index tv-logo/tv-logos by normalised channel name -> {country_dir: path}."""
    headers = {"User-Agent": UA}
    if os.environ.get("GITHUB_TOKEN"):
        headers["Authorization"] = "Bearer " + os.environ["GITHUB_TOKEN"]
    try:
        with urllib.request.urlopen(urllib.request.Request(TV_LOGOS_TREE, headers=headers), timeout=60) as r:
            tree = json.load(r)["tree"]
    except Exception as e:
        print(f"WARN tv-logos index unavailable: {e}")
        return {}
    index = {}
    for item in tree:
        p = item["path"]
        if item["type"] != "blob" or not p.startswith(("countries/", "misc/")) or not p.endswith(".png"):
            continue
        parts = p.split("/")
        country_dir = parts[1] if parts[0] == "countries" else "misc"
        stem = parts[-1][:-4]
        stem = re.sub(r"-(us|ca|uk|fr|de|it|es|au|nz|jp|cn|in|hk|sg|pl|pt|tr|ru|qa|mx|br|nl|int|vod|be|ch|at)$", "", stem)
        if "/hd/" in p or "-hz-" in stem or stem.endswith("-icon"):
            continue  # prefer plain logos over variants
        index.setdefault(_key(stem.replace("-", " ")), {}).setdefault(country_dir, p)
    return index


def tv_logos_match(index, name):
    clean = re.sub(r"\s*\([^)]*\)", "", name).strip()
    base, cc = _country(clean)
    hits = index.get(_key(base))
    if not hits:  # numbered event channels: "Stan Sport AU 03" -> "Stan Sport AU"
        base, cc = _country(re.sub(r"\s+\d+$", "", clean))
        hits = index.get(_key(base))
    if not hits:
        return None
    path = hits.get(COUNTRY_DIRS[cc]) or hits.get("international") or hits.get("misc") or next(iter(hits.values()))
    return TV_LOGOS_RAW + path


def assign(channel_ids, guide_icons, entries):
    """
    channel_ids: ids in the guide; guide_icons: id -> [icon urls from the guide];
    entries: playlist entries. Returns (id -> logo url or None, key -> logo url, report text, url -> works).
    """
    by_id = {}
    for e in entries:
        if e["id"]:
            by_id.setdefault(e["id"], []).append(e)

    index = load_tv_logos()
    candidates = {}
    for cid in channel_ids:
        plist = by_id.get(cid, [])
        name = plist[0]["name"] if plist else cid
        c = [e["logo"] for e in plist] + list(guide_icons.get(cid, []))
        m = tv_logos_match(index, name)
        if m:
            c.append(m)
        candidates[cid] = list(dict.fromkeys(u for u in c if u))
    # also find replacements for broken logos on entries with no tvg-id
    for e in entries:
        if not e["id"]:
            m = tv_logos_match(index, e["name"])
            candidates[("noid", e["name"])] = list(dict.fromkeys(u for u in [e["logo"], m] if u))

    status = check_urls(u for c in candidates.values() for u in c)
    chosen = {k: next((u for u in c if status.get(u)), None) for k, c in candidates.items()}

    lines, fixed, none = [], 0, []
    for e in entries:
        key = e["id"] or ("noid", e["name"])
        if e["logo"] and status.get(e["logo"]):
            continue
        new = chosen.get(key)
        if new:
            fixed += 1
            lines.append(f"FIXED   {e['name']}  [{e['id'] or 'no id'}]  ({e['file']})\n"
                         f"        was: {e['logo'] or '(none)'}\n        now: {new}")
        else:
            none.append(f"NONE    {e['name']}  [{e['id'] or 'no id'}]  ({e['file']})  was: {e['logo'] or '(none)'}")
    total = len(entries)
    ok = total - fixed - len(none)
    report = (f"Playlist logos: {ok} working, {fixed} broken/missing with a replacement found, "
              f"{len(none)} with no working logo anywhere.\n"
              f"Guide channels with a logo: {sum(1 for c in channel_ids if chosen.get(c))}/{len(channel_ids)}\n\n"
              + "\n".join(lines + none) + "\n")
    return {cid: chosen.get(cid) for cid in channel_ids}, chosen, report, status
