"""Match playlist channels to guide channels by name or call sign when their ids differ.

Used for playlists (like an IPTV provider's) whose tvg-ids are the provider's own and
don't exist in public guides. Exact id matches always beat name matches.

Keys, strongest first:
  cs  US/Canadian call sign, e.g. "US CBS 10 (WTSP) Tampa" <-> "WTSP-DT.us_locals1"
  s   cleaned channel name, e.g. "CA (FR) Canal D SD (P)" <-> "Canal D"
  w   cleaned name with generic words (tv, channel, network) also removed
A key only counts if it points at a single guide channel in that source; ambiguous
keys are skipped rather than guessed. Countries must agree when both sides have one.
"""
import re, unicodedata

QUALITY = r"(?:f?hd|uhd|sd|4k|8k|hevc|h265|fhd|hdr|raw|backup|alt|opt-?\d+|\d{3,4}p)"
GENERIC = {"tv", "channel", "network", "the", "television"}
ID_COUNTRY = [
    (re.compile(r"\.(us\d*|us_locals\d*)$"), "us"), (re.compile(r"\.(ca\d*)$"), "ca"),
    (re.compile(r"\.(uk|gb)\d*$"), "uk"), (re.compile(r"\.au\d*$"), "au"), (re.compile(r"\.nz\d*$"), "nz"),
    (re.compile(r"\.fr\d*$"), "fr"), (re.compile(r"\.de\d*$"), "de"), (re.compile(r"\.it\d*$"), "it"),
    (re.compile(r"\.es\d*$"), "es"), (re.compile(r"\.(pt)\d*$"), "pt"), (re.compile(r"\.(br)\d*$"), "br"),
    (re.compile(r"\.(mx)\d*$"), "mx"), (re.compile(r"\.(in)\d*$"), "in"),
]
PREFIX_COUNTRY = {"us": "us", "usa": "us", "ca": "ca", "uk": "uk", "gb": "uk", "au": "au", "nz": "nz",
                  "fr": "fr", "de": "de", "it": "it", "es": "es", "pt": "pt", "br": "br", "mx": "mx", "in": "in"}
GROUP_COUNTRY = [("usa", "us"), ("canada", "ca"), ("united kingdom", "uk"), ("uk ", "uk"), ("australia", "au"),
                 ("portugal", "pt"), ("brazil", "br"), ("italy", "it"), ("germany", "de"), ("india", "in")]
US_STATES = set("al ak az ar ca co ct de fl ga hi id il in ia ks ky la me md ma mi mn ms mo mt ne nv nh nj nm ny "
                "nc nd oh ok or pa ri sc sd tn tx ut vt va wa wv wi wy dc".split())
RANK = {"cs": 0, "s": 1, "w": 2}
CALLSIGN = re.compile(r"\b([KW][A-Z]{3})\b")          # free-text call signs: US 4-letter only
NOT_CALLSIGNS = {"CBS", "CBC", "CNN", "CTV", "CMT", "CPAC", "CNBC", "CW", "KIDS", "WWE", "WGN", "WEST", "KING",
                 "WILD", "WORLD", "WEB", "CINE", "CITY", "CHILL", "CRIME", "CRAVE", "KTV", "WTV", "CBSN", "CHEX"}
ABBREV = {"sp": "sports", "spts": "sports", "ent": "entertainment", "intl": "international", "int": "international"}


def _ascii(s):
    return unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode()


def id_country(cid):
    low = (cid or "").lower().split("@")[0]          # "WOIO431.us@HD" -> "woio431.us"
    for pat, c in ID_COUNTRY:
        if pat.search(low):
            return c
    m = re.search(r"\.([a-z]{2})\d*$", low)          # any other country suffix: .hk .gr .ch ...
    if m:
        return "uk" if m.group(1) == "ie" else m.group(1)
    return None


def _strip_name(name):
    """'CA (FR) Super Ecran 1 SD (P)' -> 'Super Ecran 1', plus the country prefix if any."""
    s = _ascii(name).strip()
    country = None
    # "MA | Boston | NBC (WBTS)" -> US state prefix
    m = re.match(r"^([A-Z]{2})\s*\|\s*[^|]+\|\s*(.+)$", s)
    if m and m.group(1).lower() in US_STATES:
        country, s = "us", m.group(2)
    m = re.match(r"^(USA|US|CA|UK|GB|AU|NZ|FR|DE|IT|ES|PT|BR|MX|IN)\b\s*(?:\(\s*FR\s*\)|-\s*FR)?\s*[:|\-]?\s*(.+)$", s,
                 re.I)
    if m:
        country, s = PREFIX_COUNTRY[m.group(1).lower()], m.group(2)
    m = re.match(r"^(.+?)\s+(USA|US|CA|UK|GB|AU|NZ|FR|DE|IT|ES|IN)$", s.strip())   # "BNN Bloomberg CA"
    if m and not country:
        country, s = PREFIX_COUNTRY[m.group(2).lower()], m.group(1)
    s = re.sub(r"\((?:[A-Z]|[A-Z]{1,2}\d?)\)", " ", s)              # (P) (D) (E) (B) (R) (H)
    s = re.sub(r"\((?:[KWC][A-Z]{2,3})\)", " ", s)                  # (WTSP) (CKY): kept as call-sign keys
    s = re.sub(r"\[[^\]]*\]", " ", s)                               # [Opt-1]
    s = re.sub(r"\b" + QUALITY + r"\b", " ", s, flags=re.I)
    return re.sub(r"\s+", " ", s).strip(" -|:"), country


def clean(name):
    """Public helper: ('US Bloomberg' -> ('Bloomberg', 'us'))."""
    return _strip_name(name)


def variant_rank(raw_id, display_name):
    """Lower is better among copies of one channel: main station over relays, HD over SD."""
    rid = ((raw_id or "") + " " + (display_name or "")).upper()
    rank = 0
    if re.search(r"-(LD|CD|LP)\d*\b", rid):        # low-power relay, not the main station
        rank += 4
    if re.search(r"-(DT|TV)([2-9]|\d\d)\b", rid):  # sub-channel (WOIO-DT2); DT1 is the main one
        rank += 2
    text = (raw_id or "").replace(".", " ") + " " + (display_name or "")
    if re.search(r"\b(4K|UHD|8K)\b", text, re.I):        # separate 4K feeds often carry a different schedule
        rank += 2
    elif not re.search(r"\b(HD|FHD)\b", text, re.I):
        rank += 1
    return rank


def same_channel_key(raw_id, display_name):
    """Equal for copies of one channel (Canal.D.ca2 / Canal.D.HD.ca2), different for Global Toronto / Calgary."""
    base = re.sub(r"\.[a-z_]+\d*$", "", raw_id or "", flags=re.I).replace(".", " ")
    base = re.sub(r"-(DT|TV|LD|CD|LP)\d*$", "", base, flags=re.I)
    return (_key(_strip_name(base)[0], weak=True), _key(_strip_name(display_name or "")[0], weak=True))


def _key(s, weak=False):
    s = re.sub(r"([a-z])([A-Z])", r"\1 \2", _ascii(s))    # SkySpCricket -> Sky Sp Cricket
    s = s.lower().replace("&", " and ").replace("+", " plus ").replace("'", "")
    words = [ABBREV.get(w, w) for w in re.split(r"[^a-z0-9]+", s) if w and w != "the"]
    if weak:
        words = [w for w in words if w not in GENERIC]
    return "".join(words)


def playlist_keys(entry):
    """Keys for one playlist entry -> (country, {(kind, key)})."""
    name, country = _strip_name(entry["name"])
    if not country:
        country = id_country(entry["id"])
    if not country:
        g = (entry.get("group") or "").lower() + " "
        country = next((c for word, c in GROUP_COUNTRY if word in g), None)
    keys = set()
    raw = _ascii(entry["name"])
    networks = re.search(r"\b(ABC|CBS|NBC|FOX|CW|PBS|MNT|MYTV|ION|UNIVISION|TELEMUNDO|UNIMAS|METV|LOC)\b", raw, re.I)
    for cs in re.findall(r"\(([KWC][A-Z]{2,3})\)", raw) + (CALLSIGN.findall(raw) if networks else []):
        if country in (None, "us", "ca") and cs.upper() not in NOT_CALLSIGNS:
            keys.add(("cs", cs.upper()))
    if name:
        k = _key(name)
        if len(k) >= 3:
            keys.add(("s", k))
        w = _key(name, weak=True)
        if len(w) >= 4:
            keys.add(("w", w))
    return country, keys


def guide_keys(raw_id, display_names):
    """Keys for one guide channel."""
    country = id_country(raw_id)
    keys = set()
    base = re.sub(r"\.[a-z_]+\d*$", "", raw_id or "", flags=re.I)
    m = re.match(r"^([KW][A-Z]{2,3}|C[BFHIJK][A-Z]{1,2})(?:-(?:DT|TV|HD|LD|CD)\d*)?$", base.split(".")[0])
    if m and country in (None, "us", "ca") and m.group(1) not in NOT_CALLSIGNS:
        keys.add(("cs", m.group(1)))
    for dn in display_names:
        dn = _ascii(dn)
        m = re.match(r"^([KW][A-Z]{2,3})(?:-(?:DT|TV|HD|LD|CD)\d*)?\b", dn)
        if m and country in (None, "us") and m.group(1) not in NOT_CALLSIGNS:
            keys.add(("cs", m.group(1)))
        for cs in re.findall(r"\(([KWC][A-Z]{2,3})(?:-(?:DT|TV|LD|CD)\d*)?\)", dn):
            if country in (None, "us", "ca") and cs not in NOT_CALLSIGNS:
                keys.add(("cs", cs))
        name, _ = _strip_name(dn)
        k = _key(name)
        if len(k) >= 3:
            keys.add(("s", k))
        w = _key(name, weak=True)
        if len(w) >= 4:
            keys.add(("w", w))
    k = _key(base.replace(".", " "))
    if len(k) >= 3:
        keys.add(("s", k))
    return country, keys


class Index:
    """Playlist-side index: (kind, key) -> {tvg-id: country}."""

    def __init__(self, entries):
        self.by_key = {}
        self.names = {}
        self.shared = {}      # tvg-id -> other channel names using the same id
        first_key = {}
        for e in entries:
            gid = e.get("gid") or e["id"]
            if not gid:
                continue
            e = dict(e, id=gid)
            if e["id"] in self.names:
                # providers sometimes reuse one id for different channels: only the first one is matched
                k = _key(_strip_name(e["name"])[0], weak=True)
                if k and k != first_key[e["id"]]:
                    self.shared.setdefault(e["id"], []).append(e["name"])
                continue
            self.names[e["id"]] = e["name"]
            first_key[e["id"]] = _key(_strip_name(e["name"])[0], weak=True)
            country, keys = playlist_keys(e)
            for k in keys:
                self.by_key.setdefault(k, {}).setdefault(e["id"], country)

    def add_names(self, gid, names, country):
        """Extra names for a channel (e.g. iptv-org alternative names)."""
        for n in names:
            name, _ = _strip_name(n)
            k = _key(name)
            if len(k) >= 3:
                self.by_key.setdefault(("s", k), {}).setdefault(gid, country)

    def lookup(self, raw_id, display_names):
        """Return {tvg-id: kind} this guide channel could stand in for."""
        if "dummy" in (raw_id or "").lower():      # placeholder channels with no real schedule
            return {}
        country, keys = guide_keys(raw_id, display_names)
        hits = {}
        for kind, key in keys:
            for wid, pc in self.by_key.get((kind, key), {}).items():
                if pc and country and pc != country:
                    continue
                if kind == "w" and not (pc and country):   # loose names only within a known country
                    continue
                if wid not in hits or RANK[kind] < RANK[hits[wid]]:
                    hits[wid] = kind
        return hits
