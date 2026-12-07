"""Pick a working logo for every guide channel and report broken playlist logos.

Logo candidates, in order:
  1. the logo your playlist gives the channel (tvg-logo)
  2. the logo the guide source gives it (<icon src>)
  3. a match by channel name in the tv-logo/tv-logos collection on GitHub
Every URL is checked; the first one that actually returns an image is used.
Nothing is downloaded into the repo - the guide just links to the working URL.
"""
import json, os, re, time, urllib.error, urllib.request

import matching
from concurrent.futures import ThreadPoolExecutor

UA = "Grainer-EPG/1.0 (+https://github.com/limperstickhelp23/Grainer; logo availability check)"
TV_LOGOS_TREE = "https://api.github.com/repos/tv-logo/tv-logos/git/trees/main?recursive=1"
TV_LOGOS_RAW = "https://raw.githubusercontent.com/tv-logo/tv-logos/main/"

COUNTRY_DIRS = {
    "us": "united-states", "ca": "canada", "uk": "united-kingdom", "fr": "france", "de": "germany",
    "it": "italy", "es": "spain", "au": "australia", "nz": "new-zealand", "jp": "japan", "cn": "china",
    "in": "india", "hk": "hong-kong", "sg": "singapore", "pl": "poland", "pt": "portugal", "tr": "turkey",
    "ru": "russia", "qa": "qatar", "mx": "mexico", "br": "brazil", "nl": "netherlands", "eu": "international",
}
NOISE = {"hd", "uhd", "4k", "8k", "sd", "hdr", "tv", "channel", "network", "the"}


def _direct(url):
    """github.com/<o>/<r>/blob/<ref>/<path>?raw=true -> raw.githubusercontent.com/<o>/<r>/<ref>/<path>"""
    m = re.match(r"https://github\.com/([^/]+)/([^/]+)/(?:blob|raw)/(.+?)(\?raw=true)?$", url)
    return f"https://raw.githubusercontent.com/{m.group(1)}/{m.group(2)}/{m.group(3)}" if m else url


def _check(url, timeout=10):
    """'ok' = loads as an image, 'broken' = definitely gone, 'unknown' = site refused or timed out."""
    try:
        req = urllib.request.Request(_direct(url), headers={"User-Agent": UA, "Accept": "image/*,*/*;q=0.8"})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            ctype = (r.headers.get("Content-Type") or "").lower()
            head = r.read(2048)
    except urllib.error.HTTPError as e:
        return "broken" if e.code in (404, 410) else "unknown"
    except urllib.error.URLError as e:
        reason = str(getattr(e, "reason", e)).lower()
        return "broken" if ("name or service not known" in reason or "nodename" in reason
                            or "no address" in reason or "certificate" in reason) else "unknown"
    except Exception:
        return "unknown"
    sniff = head.lstrip()[:512].lower()
    if (ctype.startswith("image/") or head[:8] == b"\x89PNG\r\n\x1a\n" or head[:3] == b"\xff\xd8\xff"
            or head[:4] in (b"GIF8", b"RIFF") or sniff.startswith(b"<svg")
            or (sniff.startswith(b"<?xml") and b"<svg" in sniff)):
        return "ok"
    return "broken"  # loads, but it's a web page or error text, not an image


def check_urls(urls):
    urls = sorted({u for u in urls if u and u.startswith(("http://", "https://"))})
    with ThreadPoolExecutor(max_workers=16) as ex:
        status = dict(zip(urls, ex.map(_check, urls)))
    retry = [u for u, st in status.items() if st == "unknown"][:300]
    if retry:  # second, gentler pass for sites that rate-limited or refused the first burst (capped)
        time.sleep(10)
        with ThreadPoolExecutor(max_workers=8) as ex:
            status.update(zip(retry, ex.map(lambda u: _check(u, 10), retry)))
    return status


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


def _lookup_shortening(index, base, country_dir):
    """'Willow Cricket' -> try 'Willow Cricket', then 'Willow' (same country only for shortened names)."""
    words = base.split()
    for n in range(len(words), 0, -1):
        k = _key(" ".join(words[:n]))
        if len(k) < (3 if n == len(words) else 4):
            break
        hits = index.get(k)
        if hits and (n == len(words) or country_dir in hits):
            return hits
    return None


def tv_logos_match(index, name):
    clean = re.sub(r"\s*\([^)]*\)", "", name).strip()
    base, cc = _country(clean)
    hits = index.get(_key(base))
    if not hits:  # provider-style names: "US Bloomberg", "CA (FR) Canal D SD (P)", "UK: Sky Sports Cricket"
        b2, c2 = matching.clean(name)
        if b2:
            base, cc = b2, (c2 if c2 in COUNTRY_DIRS else cc)
            hits = _lookup_shortening(index, base, COUNTRY_DIRS[cc])
    if not hits:  # numbered event channels: "Stan Sport AU 03" -> "Stan Sport AU"
        base, cc = _country(re.sub(r"\s+\d+$", "", clean))
        hits = index.get(_key(base))
    if not hits:
        return None
    path = (hits.get(COUNTRY_DIRS[cc]) or hits.get("international") or hits.get("misc")
            or hits.get("united-states") or hits.get("united-kingdom") or next(iter(hits.values())))
    return TV_LOGOS_RAW + path


def load_overrides(path):
    out = {}
    if os.path.exists(path):
        for line in open(path, encoding="utf-8"):
            if line.lstrip().startswith("#") or "=" not in line:
                continue
            key, url = (x.strip() for x in line.split("=", 1))
            if key and url.startswith(("http://", "https://")):
                out[key] = url
    return out


def assign(channel_ids, guide_icons, entries, overrides=None, org_logos=None):
    """
    channel_ids: ids in the guide; guide_icons: id -> [icon urls from the guide];
    entries: playlist entries. Returns (id -> logo url or None, key -> logo url, report text, url -> works).
    """
    by_id = {}
    for e in entries:
        if e.get("gid") or e["id"]:
            by_id.setdefault(e.get("gid") or e["id"], []).append(e)

    overrides = overrides or {}
    org_logos = org_logos or {}
    index = load_tv_logos()
    candidates = {}
    for cid in channel_ids:
        plist = by_id.get(cid, [])
        name = plist[0]["name"] if plist else cid
        m = tv_logos_match(index, name)
        ov = overrides.get(cid) or next((overrides[e["name"]] for e in plist if e["name"] in overrides), None)
        # guide icons last, secure (https) ones first
        gi = sorted(guide_icons.get(cid, []), key=lambda u: (not u.startswith("https://"), "tmsimg" in u))
        og = org_logos.get(cid)
        c = ([ov] if ov else []) + [e["logo"] for e in plist] + ([m] if m else []) + ([og] if og else []) + gi
        candidates[cid] = list(dict.fromkeys(u for u in c if u))
    # also find replacements for broken logos on entries with no tvg-id
    for e in entries:
        if not e["id"]:
            m = tv_logos_match(index, e["name"])
            candidates[("noid", e["name"])] = list(dict.fromkeys(
                u for u in [overrides.get(e["name"]), e["logo"], m, org_logos.get(e.get("gid") or e["name"])] if u))

    status = check_urls(u for c in candidates.values() for u in c)
    playlist_logos = {e["logo"] for e in entries if e["logo"]}

    mine = playlist_logos | set(overrides.values())

    def usable(u):  # your own logos (playlist or override) are kept unless definitely broken
        return status.get(u) == "ok" or (u in mine and status.get(u) == "unknown")
    chosen = {k: next((u for u in c if usable(u)), None) for k, c in candidates.items()}

    lines, fixed, none, unverified = [], 0, [], []
    for key, url in sorted(overrides.items()):
        if status.get(url) == "broken":
            lines.append(f"OVERRIDE BROKEN  {key}: {url}  (fell back to the next working logo)")
    for e in entries:
        key = e["id"] or ("noid", e["name"])
        ov = overrides.get(e["id"]) or overrides.get(e["name"])
        if ov and usable(ov):
            continue
        st = status.get(e["logo"])
        if st == "ok":
            continue
        if st == "unknown":
            unverified.append(f"KEPT    {e['name']}  [{e['id'] or 'no id'}]  site refused the check: {e['logo']}")
            continue
        new = chosen.get(key)
        if new:
            fixed += 1
            lines.append(f"FIXED   {e['name']}  [{e['id'] or 'no id'}]  ({e['file']})\n"
                         f"        was: {e['logo'] or '(none)'}\n        now: {new}")
        else:
            none.append(f"NONE    {e['name']}  [{e['id'] or 'no id'}]  ({e['file']})  was: {e['logo'] or '(none)'}")
    total = len(entries)
    ok = total - fixed - len(none) - len(unverified)
    report = (f"Playlist logos: {ok} working, {fixed} broken/missing with a replacement found, "
              f"{len(none)} with no working logo anywhere, {len(unverified)} kept unverified (site blocked the check).\n"
              f"Guide channels with a logo: {sum(1 for c in channel_ids if chosen.get(c))}/{len(channel_ids)}\n\n"
              + "\n".join(lines + none + unverified) + "\n")
    working = {u for u in status if usable(u)}
    return {cid: chosen.get(cid) for cid in channel_ids}, chosen, report, working
