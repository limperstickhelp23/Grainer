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
import gzip, io, os, re, sys, tempfile, urllib.request
import xml.etree.ElementTree as ET

import logos, playlists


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
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 epg-filter"})
    resp = urllib.request.urlopen(req, timeout=300)
    raw = io.BufferedReader(resp, buffer_size=1 << 20)
    return gzip.GzipFile(fileobj=raw) if raw.peek(2)[:2] == b"\x1f\x8b" else raw


def main(channels, sources, out):
    here = os.path.dirname(os.path.abspath(sources))
    all_entries = playlists.read_entries(channels)
    is_adult = playlists.load_adult_filter(os.path.join(here, "adult_filter.txt"))
    removed = [(e, is_adult(e)) for e in all_entries]
    removed = [(e, w) for e, w in removed if w]
    entries = [e for e in all_entries if not is_adult(e)]

    with open("adult_removed.txt", "w", encoding="utf-8") as f:
        f.write(f"{len(removed)} adult entries removed (matched word in brackets):\n")
        f.writelines(f"  {e['name']}  [{e['id'] or 'no id'}]  group={e['group']!r}  ({e['file']})  [{w}]\n"
                     for e, w in removed)
    print(f"Adult filter removed {len(removed)} entries")
    files = playlists.find_files(channels)
    wanted = {e["id"] for e in entries if e["id"]}
    print(f"Scanned {len(files)} playlist file(s): {len(entries)} entries, {len(wanted)} unique tvg-ids")
    for f in files:
        print("   ", os.path.relpath(f, channels) if os.path.isdir(channels) else f)
    urls = [l.strip() for l in open(sources) if l.strip() and not l.startswith("#")]
    aliases = load_aliases(os.path.join(here, "aliases.txt"))
    overrides = logos.load_overrides(os.path.join(here, "logo_overrides.txt"))
    catalog = gzip.open("all_ids.txt.gz", "wt", encoding="utf-8")
    found = set()            # ids that got programmes from some source
    channel_xml = {}         # id -> <channel> xml (from the winning source)
    fallback_channel = {}    # id -> <channel> xml seen with no programmes anywhere yet
    prog_file = tempfile.NamedTemporaryFile("w+", encoding="utf-8", delete=False)
    seen_prog = set()
    report = []                # per-source lines for report.txt
    all_ids = {}               # every channel id that has programmes -> (source, display name)

    for url in urls:
        here_chan, here_progs = {}, {}
        names, with_progs, err = {}, set(), ""
        try:
            for _, el in ET.iterparse(open_source(url), events=("end",)):
                if el.tag == "channel":
                    raw_id = el.get("id")
                    dn = el.find("display-name")
                    names[raw_id] = dn.text if dn is not None else ""
                    cid = aliases.get(raw_id, raw_id)
                    if cid != raw_id:
                        el.set("id", cid)
                    if cid in wanted and cid not in found:
                        here_chan[cid] = ET.tostring(el, encoding="unicode")
                    el.clear()
                elif el.tag == "programme":
                    raw_id = el.get("channel")
                    with_progs.add(raw_id)
                    cid = aliases.get(raw_id, raw_id)
                    if cid != raw_id:
                        el.set("channel", cid)
                    if cid in wanted and cid not in found:
                        key = (cid, el.get("start"))
                        if key not in seen_prog:
                            seen_prog.add(key)
                            here_progs.setdefault(cid, []).append(ET.tostring(el, encoding="unicode"))
                    el.clear()
        except Exception as e:
            err = f"{type(e).__name__}: {e}"
            print(f"WARN {url}: {err}", file=sys.stderr)
        src_name = url.rsplit("/", 1)[-1] if "mjh.nz" not in url else url.split("mjh.nz/")[1]
        for cid in with_progs:
            all_ids.setdefault(cid, (src_name, names.get(cid, "")))
            catalog.write(f"{cid}\t{src_name}\t{names.get(cid, '')}\n")

        won = 0
        for cid, progs in here_progs.items():
            found.add(cid)
            won += 1
            channel_xml[cid] = here_chan.get(cid) or fallback_channel.get(cid) or \
                f'<channel id="{cid}"><display-name>{cid}</display-name></channel>'
            prog_file.writelines(progs)
        for cid, xml in here_chan.items():
            if cid not in found:
                fallback_channel.setdefault(cid, xml)
        line = (f"{url.rsplit('/', 1)[-1]}: channels={len(names)} with_programmes={len(with_progs)} "
                f"won={won} programmes_kept={sum(len(here_progs[c]) for c in here_progs)}"
                + (f"  ERROR {err}" if err else ""))
        print(line); report.append(line)

    catalog.close()
    # channels listed somewhere but with no schedule anywhere: keep the name/logo
    for cid in set(fallback_channel) - found:
        channel_xml[cid] = fallback_channel[cid]
    chosen_by_key = apply_logos(channel_xml, entries, overrides)
    write_fixed_playlists(channels, files, entries, chosen_by_key, is_adult, overrides)

    prog_file.flush(); prog_file.seek(0)
    with gzip.open(out, "wt", encoding="utf-8", compresslevel=9) as w:
        w.write('<?xml version="1.0" encoding="UTF-8"?>\n<tv generator-info-name="Grainer">\n')
        for cid in sorted(channel_xml):
            w.write(channel_xml[cid])
        for chunk in iter(lambda: prog_file.read(1 << 20), ""):
            w.write(chunk)
        w.write("</tv>\n")
    prog_file.close(); os.unlink(prog_file.name)

    missing = sorted(wanted - found)
    print(f"\nMatched {len(found)}/{len(wanted)} ids with programmes. Missing {len(missing)}.")
    with open("missing_ids.txt", "w") as f:
        f.write("\n".join(missing) + "\n")
    write_report(report, missing, all_ids)


def apply_logos(channel_xml, entries, overrides):
    """Give every guide channel a working <icon>; write logos_report.txt."""
    if os.environ.get("SKIP_LOGOS"):
        return {"__working__": set()}
    parsed = {cid: ET.fromstring(x) for cid, x in channel_xml.items()}
    guide_icons = {cid: [i.get("src") for i in el.findall("icon") if i.get("src")] for cid, el in parsed.items()}
    per_channel, chosen_by_key, report, working = logos.assign(list(parsed), guide_icons, entries, overrides)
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
                    ov = overrides.get(cid) or overrides.get(name)
                    if ov and new == ov:
                        pass  # your override wins even over a working logo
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
    main(*sys.argv[1:4])
