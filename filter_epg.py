#!/usr/bin/env python3
"""Filter XMLTV guides down to the tvg-ids used in your playlists.

Usage: python filter_epg.py channels/ sources.txt epg.xml.gz
The first argument is a folder: every .m3u/.m3u8 file in it (and its
subfolders) is scanned for tvg-ids. A single playlist file also works.
Streams each source (never loads a whole guide into memory) and keeps only
<channel>/<programme> elements whose id is in the playlist.

A source only "wins" a channel if it actually has programmes for it, so a
source that lists a channel with an empty schedule can't block a later one.
"""
import collections, gzip, io, os, re, sys, tempfile, urllib.request
import xml.etree.ElementTree as ET

import iptv_org, logos, matching, playlists


def load_aliases(path):
    aliases = {}
    if os.path.exists(path):
        for line in open(path, encoding="utf-8"):
            if "=" in line and not line.lstrip().startswith("# "):
                src, dst = (x.strip() for x in line.rsplit("=", 1))
                if src and dst:
                    aliases[src] = dst
    return aliases


def open_source(url):
    if not url.startswith(("http://", "https://", "file:")):
        raw = open(url, "rb")
        return gzip.GzipFile(fileobj=raw) if raw.peek(2)[:2] == b"\x1f\x8b" else raw
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 epg-filter"})
    resp = urllib.request.urlopen(req, timeout=300)
    raw = io.BufferedReader(resp, buffer_size=1 << 20)
    return gzip.GzipFile(fileobj=raw) if raw.peek(2)[:2] == b"\x1f\x8b" else raw


def read_sources(path):
    """sources.txt lines -> [(label, url, is_provider)]. 'secret:NAME' reads the URL from env var NAME."""
    out = []
    for line in open(path, encoding="utf-8"):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("local:"):
            path = line.split(":", 1)[1].strip()
            out.append((line, os.path.abspath(path) if os.path.exists(path) else "", False))
            continue
        if line.startswith("secret:"):
            name = line.split(":", 1)[1].strip()
            url = os.environ.get(name, "").strip()
            out.append((f"secret:{name}", url, True))
        else:
            label = line.rsplit("/", 1)[-1] if "mjh.nz" not in line else line.split("mjh.nz/")[1]
            out.append((label, line, False))
    return out


def main(channels, sources, out):
    here = os.path.dirname(os.path.abspath(sources))
    all_entries = playlists.read_entries(channels)
    adult_match = playlists.load_adult_filter(os.path.join(here, "adult_filter.txt"))
    skip_group = playlists.load_skip_groups(os.path.join(here, "skip_groups.txt"))
    skipped = [e for e in all_entries if skip_group(e)]
    print(f"Skipped {len(skipped)} entries in groups listed in skip_groups.txt")

    def is_adult(e):  # also used to leave skipped groups out of fixed_playlists/
        return None if skip_group(e) else adult_match(e)

    def is_dropped(e):
        return skip_group(e) or bool(adult_match(e))
    removed = [(e, is_adult(e)) for e in all_entries]
    removed = [(e, w) for e, w in removed if w]
    entries = [e for e in all_entries if not is_dropped(e)]
    with open("adult_removed.txt", "w", encoding="utf-8") as f:
        f.write(f"{len(removed)} adult entries removed (matched word in brackets):\n")
        f.writelines(f"  {e['name']}  [{e['id'] or 'no id'}]  group={e['group']!r}  ({e['file']})  [{w}]\n"
                     for e, w in removed)
    print(f"Adult filter removed {len(removed)} entries")
    files = playlists.find_files(channels)
    wanted = {e["gid"] for e in entries if e["gid"]}
    print(f"Scanned {len(files)} playlist file(s): {len(entries)} entries, {len(wanted)} unique tvg-ids")
    for f in files:
        print("   ", os.path.relpath(f, channels) if os.path.isdir(channels) else f)

    srcs = read_sources(sources)
    aliases = load_aliases(os.path.join(here, "aliases.txt"))
    overrides = logos.load_overrides(os.path.join(here, "logo_overrides.txt"))
    index = matching.Index(entries)
    org = iptv_org.IptvOrg()
    org_logos, n_org = {}, 0
    if org.available:
        first = {}
        for e in entries:
            if e["gid"]:
                first.setdefault(e["gid"], e)
        for gid, e in first.items():
            cid = org.find(e)
            if cid:
                n_org += 1
                index.add_names(gid, org.names(cid), org.country(cid))
                lg = org.logo(cid)
                if lg:
                    org_logos[gid] = lg
        print(f"iptv-org: recognised {n_org} channels, {len(org_logos)} with a logo")
    catalog = gzip.open("all_ids.txt.gz", "wt", encoding="utf-8")
    tmpdir = tempfile.mkdtemp(prefix="grainer-")
    per_source = []   # dicts: exact {wid: raw}, named {wid: (raw, kind)}, chan {raw: xml}, names {raw: name}
    report, all_ids, ambiguous = [], {}, []

    # ---- pass 1: stream every source, keep candidate channels/programmes on disk ----
    for i, (label, url, provider) in enumerate(srcs):
        chan, names, dnames, hits = {}, {}, {}, {}
        with_progs, n_prog, err = collections.Counter(), 0, ""
        tmp = open(os.path.join(tmpdir, f"{i}.tsv"), "w", encoding="utf-8", newline="\n")
        if not url:
            err = ("not present this run (the grab step was skipped or failed)" if label.startswith("local:")
                   else "not configured (add it under Settings > Secrets and variables > Actions)")
        else:
            try:
                for _, el in ET.iterparse(open_source(url), events=("end",)):
                    if el.tag == "channel":
                        raw = el.get("id") or ""
                        dns = [d.text or "" for d in el.findall("display-name")]
                        names[raw] = dns[0] if dns else ""
                        cid = aliases.get(raw, raw)
                        h = index.lookup(raw, dns)    # also when the id is used exactly by another playlist
                        if cid in wanted or h:
                            chan[raw] = ET.tostring(el, encoding="unicode")
                            if h:
                                hits[raw] = h
                        el.clear()
                    elif el.tag == "programme":
                        raw = el.get("channel") or ""
                        with_progs[raw] += 1
                        if aliases.get(raw, raw) in wanted or raw in hits:
                            x = ET.tostring(el, encoding="unicode")
                            x = x.replace("\r\n", " ").replace("\r", " ").replace("\n", " ")
                            tmp.write(raw.replace("\t", " ") + "\t" + x + "\n")
                            n_prog += 1
                        el.clear()
            except Exception as e:
                err = f"{type(e).__name__}: {e}"
                print(f"WARN {label}: {err}", file=sys.stderr)
        tmp.close()
        for raw in with_progs:
            all_ids.setdefault(raw, (label, names.get(raw, "")))
            catalog.write(f"{raw}\t{label}\t{names.get(raw, '')}\n")
        exact = {}
        for raw in with_progs:
            cid = aliases.get(raw, raw)
            if cid in wanted:
                exact.setdefault(cid, raw)
        # name candidates: per tvg-id keep the strongest kind; copies of one channel (HD/SD,
        # station/relay) are resolved by preference, genuinely different channels are skipped
        cands = {}
        for raw, h in hits.items():
            if not with_progs.get(raw):
                continue
            for wid, kind in h.items():
                cands.setdefault(wid, []).append((matching.RANK[kind], kind, raw))
        named = {}
        for wid, lst in cands.items():
            top = min(r for r, _, _ in lst)
            lst = [(k, raw) for r, k, raw in lst if r == top]
            kind = lst[0][0]
            raws = sorted({raw for _, raw in lst})
            if len(raws) > 1 and kind != "cs":
                keys = {matching.same_channel_key(r, names.get(r, "")) for r in raws}
                if len(keys) > 1:
                    ambiguous.append(f"{wid}  ({index.names.get(wid, '')})  [{label}] "
                                     f"could be: {', '.join(raws[:4])}")
                    continue
            raw = min(raws, key=lambda r: (matching.variant_rank(r, names.get(r, "")), -with_progs[r], len(r), r))
            named[wid] = (raw, kind)
        per_source.append({"label": label, "provider": provider, "exact": exact, "named": named,
                           "chan": chan, "names": names})
        line = (f"{label}: channels={len(names)} with_programmes={len(with_progs)} exact={len(exact)} "
                f"name_matches={len(named)} candidate_programmes={n_prog}" + (f"  ERROR {err}" if err else ""))
        print(line); report.append(line)
    catalog.close()

    # ---- choose a winner per tvg-id: exact (public) > name (public) > provider ----
    TIER = {("exact", False): 0, ("cs", False): 1, ("s", False): 1, ("w", False): 2,
            ("exact", True): 3, ("cs", True): 4, ("s", True): 4, ("w", True): 5}
    winner = {}   # wid -> (tier, source index, raw, kind)
    for i, src in enumerate(per_source):
        cands = [(wid, raw, "exact") for wid, raw in src["exact"].items()] + \
                [(wid, raw, kind) for wid, (raw, kind) in src["named"].items()]
        for wid, raw, kind in cands:
            t = (TIER[(kind, src["provider"])], i)
            if wid not in winner or t < winner[wid][:2]:
                winner[wid] = (t[0], i, raw, kind)
    serve = collections.defaultdict(list)   # (source index, raw) -> [wid]
    for wid, (_, i, raw, _) in winner.items():
        serve[(i, raw)].append(wid)

    names_only = {e["gid"] for e in entries if not e["id"]}
    channel_xml = {}
    for wid, (_, i, raw, kind) in winner.items():
        x = per_source[i]["chan"].get(raw)
        try:
            el = ET.fromstring(x) if x else ET.Element("channel")
        except ET.ParseError:
            el = ET.Element("channel")
        el.set("id", wid)
        if wid in names_only or not el.findall("display-name"):
            dn = ET.Element("display-name")
            dn.text = index.names.get(wid, wid)
            el.insert(0, dn)
        channel_xml[wid] = ET.tostring(el, encoding="unicode")
    # channels a source lists without any schedule: keep their name/logo entry
    for src in per_source:
        for raw, x in src["chan"].items():
            cid = aliases.get(raw, raw)
            if cid in wanted and cid not in channel_xml:
                try:
                    el = ET.fromstring(x)
                except ET.ParseError:
                    continue
                el.set("id", cid)
                channel_xml[cid] = ET.tostring(el, encoding="unicode")

    with open("name_matches.txt", "w", encoding="utf-8") as f:
        rows = sorted((wid, w) for wid, w in winner.items() if w[3] != "exact")
        f.write(f"{len(rows)} channels matched by name or call sign (fix a wrong one with aliases.txt):\n")
        for wid, (_, i, raw, kind) in rows:
            src = per_source[i]
            f.write(f"  {wid}  ({index.names.get(wid, '')})  ->  {raw}  ({src['names'].get(raw, '')})"
                    f"  [{src['label']}, {'call sign' if kind == 'cs' else 'name'}]\n")
        if ambiguous:
            f.write(f"\nSkipped as ambiguous ({len(ambiguous)}):\n" + "".join(f"  {a}\n" for a in ambiguous))
        if index.shared:
            f.write(f"\nIds your playlist reuses for different channels ({len(index.shared)}); the guide follows the "
                    f"first name, and a player will show that schedule on all of them:\n")
            for wid, others in sorted(index.shared.items()):
                f.write(f"  {wid}: {index.names[wid]}  |  also: {', '.join(others[:4])}\n")

    chosen_by_key = apply_logos(channel_xml, entries, overrides, org_logos)
    write_fixed_playlists(channels, files, entries, chosen_by_key, is_dropped, overrides)

    # ---- pass 2: write the guide ----
    seen, n_written, bad_lines = set(), 0, 0
    # drop listings that ended more than 12 hours ago (XMLTV times compare as text once made UTC)
    import datetime
    cutoff = (datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(hours=12)).strftime("%Y%m%d%H%M%S")

    def ended_before_cutoff(el):
        stop = el.get("stop") or ""
        m = re.match(r"(\d{14})\s*([+-]\d{4})?", stop)
        if not m:
            return False
        t = datetime.datetime.strptime(m.group(1), "%Y%m%d%H%M%S")
        if m.group(2):
            sign = 1 if m.group(2)[0] == "+" else -1
            t -= sign * datetime.timedelta(hours=int(m.group(2)[1:3]), minutes=int(m.group(2)[3:5]))
        return t.strftime("%Y%m%d%H%M%S") < cutoff
    with gzip.open(out, "wt", encoding="utf-8", compresslevel=9) as w:
        w.write('<?xml version="1.0" encoding="UTF-8"?>\n<tv generator-info-name="Grainer">\n')
        for cid in sorted(channel_xml):
            w.write(channel_xml[cid])
        for i in range(len(per_source)):
            with open(os.path.join(tmpdir, f"{i}.tsv"), encoding="utf-8", newline="\n") as tmp:
                for line in tmp:
                    raw, _, x = line.rstrip("\n").partition("\t")
                    targets = serve.get((i, raw))
                    if not targets:
                        continue
                    try:
                        el = ET.fromstring(x)
                    except ET.ParseError:
                        bad_lines += 1
                        continue
                    if ended_before_cutoff(el):
                        continue
                    for wid in targets:
                        key = (wid, el.get("start"))
                        if key in seen:
                            continue
                        seen.add(key)
                        el.set("channel", wid)
                        w.write(ET.tostring(el, encoding="unicode"))
                        n_written += 1
            os.unlink(os.path.join(tmpdir, f"{i}.tsv"))
        w.write("</tv>\n")
    os.rmdir(tmpdir)
    if bad_lines:
        print(f"WARN skipped {bad_lines} unreadable programme entries")

    found = set(winner)
    missing = sorted(wanted - found)
    by_kind = collections.Counter(w[3] if w[3] == "exact" else "name" for w in winner.values())
    print(f"\nMatched {len(found)}/{len(wanted)} ids ({by_kind['exact']} exact, {by_kind['name']} by name/call sign),"
          f" {n_written} programmes. Missing {len(missing)}.")
    group_of = {}
    for e in entries:
        group_of.setdefault(e["gid"], e.get("group", ""))
    grabbed = {wid for wid, w in winner.items() if per_source[w[1]]["label"].startswith("local:")}
    with open("grab_needed.txt", "w", encoding="utf-8") as f:
        for gid in sorted(set(missing) | grabbed):
            f.write(f"{gid}\t{index.names.get(gid, gid)}\t{group_of.get(gid, '')}\n")
    print(f"{len(grabbed)} channels came from the grabber")
    with open("missing_ids.txt", "w", encoding="utf-8") as f:
        f.write("\n".join(f"{m}\t{index.names.get(m, '')}" for m in missing) + "\n")
    write_report(report, missing, all_ids)


def apply_logos(channel_xml, entries, overrides, org_logos=None):
    """Give every guide channel a working <icon>; write logos_report.txt."""
    if os.environ.get("SKIP_LOGOS"):
        return {"__working__": set()}
    parsed = {cid: ET.fromstring(x) for cid, x in channel_xml.items()}
    guide_icons = {cid: [i.get("src") for i in el.findall("icon") if i.get("src")] for cid, el in parsed.items()}
    per_channel, chosen_by_key, report, working = logos.assign(list(parsed), guide_icons, entries, overrides, org_logos)
    chosen_by_key["__working__"] = working
    for cid, el in parsed.items():
        url = per_channel.get(cid)
        if url:
            for old in el.findall("icon"):
                el.remove(old)
            icon = ET.Element("icon", src=url)
            names = el.findall("display-name")
            el.insert(len(names), icon)
            channel_xml[cid] = ET.tostring(el, encoding="unicode")
    with open("logos_report.txt", "w", encoding="utf-8") as f:
        f.write(report)
    print(report.splitlines()[0])
    return chosen_by_key


def write_fixed_playlists(channels, files, entries, chosen_by_key, is_adult, overrides):
    """Copy each playlist into fixed_playlists/: adult entries removed, broken logos swapped."""
    base = channels if os.path.isdir(channels) else os.path.dirname(channels)
    attr = re.compile(r'([\w-]+)="([^"]*)"')
    for f in files:
        rel = os.path.relpath(f, base)
        dest = os.path.join("fixed_playlists", rel)
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        with open(f, encoding="utf-8-sig", errors="replace") as src, open(dest, "w", encoding="utf-8") as out:
            skipping = False
            for line in src:
                if skipping:  # drop the adult entry's option lines and its stream URL
                    if line.strip() and not line.startswith("#"):
                        skipping = False
                    continue
                if line.startswith("#EXTINF"):
                    a = dict(attr.findall(line))
                    cid, name = a.get("tvg-id", "").strip(), a.get("tvg-name", "").strip()
                    title = line.rstrip("\n").rsplit('",', 1)[-1].strip() if '",' in line else ""
                    if is_adult({"id": cid, "name": name or title, "title": title,
                                 "group": a.get("group-title", "")}):
                        skipping = True
                        continue
                    new = chosen_by_key.get(cid) if cid else chosen_by_key.get(("noid", name))
                    old = a.get("tvg-logo", "")
                    ov = overrides.get(name) or overrides.get(title) or overrides.get(cid)
                    if ov:
                        new = ov  # your override wins, per channel name first (ids can be shared)
                    elif old in chosen_by_key.get("__working__", set()):
                        new = None
                    if new and new != old:
                        if 'tvg-logo="' in line:
                            line = line.replace(f'tvg-logo="{old}"', f'tvg-logo="{new}"', 1)
                        else:
                            line = line.replace("#EXTINF:-1 ", f'#EXTINF:-1 tvg-logo="{new}" ', 1)
                out.write(line)


def _norm(s):
    s = (s or "").lower().replace("+", "plus").replace("&", "and")
    s = re.sub(r"\.(us2|ca2|uk|fr|de|it|es|pl|jp|hk|sg|ca|au|nz|distro)$", "", s)
    s = re.sub(r"\b(hd|uhd|4k|sd|channel|tv)\b", " ", s.replace(".", " "))
    return re.sub(r"[^a-z0-9]", "", s)


def write_report(report, missing, all_ids):
    by_norm = {}
    for cid, (src, name) in all_ids.items():
        for key in {_norm(cid), _norm(name)}:
            if len(key) >= 3:
                by_norm.setdefault(key, []).append(f"{cid}  [{src}] {name}")
    with open("report.txt", "w", encoding="utf-8") as f:
        f.write("== Sources ==\n" + "\n".join(report) + "\n\n== Missing ids: close matches ==\n")
        for mid in missing:
            k = _norm(mid)
            hits = by_norm.get(k, []) if len(k) >= 3 else []
            if not hits and len(k) >= 5:
                hits = [h for key, v in by_norm.items() if k in key or key in k and len(key) >= 5 for h in v]
            f.write(f"{mid}\n" + "".join(f"    {h}\n" for h in sorted(set(hits))[:8]))


if __name__ == "__main__":
    try:
        main(*sys.argv[1:4])
    except Exception:
        import traceback
        traceback.print_exc()          # shows in the Actions log
        with open("build_error.txt", "w") as f:
            traceback.print_exc(file=f)
        sys.exit(1)
