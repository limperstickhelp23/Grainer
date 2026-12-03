#!/usr/bin/env python3
"""Filter XMLTV guides down to the tvg-ids used in an M3U playlist.

Usage: python filter_epg.py playlist.m3u sources.txt epg.xml.gz
Streams each source (never loads a whole guide into memory) and keeps only
<channel>/<programme> elements whose id is in the playlist.

A source only "wins" a channel if it actually has programmes for it, so a
source that lists a channel with an empty schedule can't block a later one.
"""
import gzip, io, os, re, sys, tempfile, urllib.request
import xml.etree.ElementTree as ET


def playlist_ids(path):
    text = open(path, encoding="utf-8", errors="replace").read()
    return {i for i in re.findall(r'tvg-id="([^"]*)"', text) if i.strip()}


def open_source(url):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 epg-filter"})
    resp = urllib.request.urlopen(req, timeout=300)
    raw = io.BufferedReader(resp, buffer_size=1 << 20)
    return gzip.GzipFile(fileobj=raw) if raw.peek(2)[:2] == b"\x1f\x8b" else raw


def main(m3u, sources, out):
    wanted = playlist_ids(m3u)
    urls = [l.strip() for l in open(sources) if l.strip() and not l.startswith("#")]
    found = set()            # ids that got programmes from some source
    channel_xml = {}         # id -> <channel> xml (from the winning source)
    fallback_channel = {}    # id -> <channel> xml seen with no programmes anywhere yet
    prog_file = tempfile.NamedTemporaryFile("w+", encoding="utf-8", delete=False)
    seen_prog = set()

    for url in urls:
        here_chan, here_progs = {}, {}
        try:
            for _, el in ET.iterparse(open_source(url), events=("end",)):
                if el.tag == "channel":
                    cid = el.get("id")
                    if cid in wanted and cid not in found:
                        here_chan[cid] = ET.tostring(el, encoding="unicode")
                    el.clear()
                elif el.tag == "programme":
                    cid = el.get("channel")
                    if cid in wanted and cid not in found:
                        key = (cid, el.get("start"))
                        if key not in seen_prog:
                            seen_prog.add(key)
                            here_progs.setdefault(cid, []).append(ET.tostring(el, encoding="unicode"))
                    el.clear()
        except Exception as e:
            print(f"WARN {url}: {e}", file=sys.stderr)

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
        print(f"{url}: {won} channels with programmes, "
              f"{sum(len(here_progs[c]) for c in here_progs)} programmes")

    prog_file.flush(); prog_file.seek(0)
    with gzip.open(out, "wt", encoding="utf-8", compresslevel=9) as w:
        w.write('<?xml version="1.0" encoding="UTF-8"?>\n<tv generator-info-name="Grainer">\n')
        for cid in sorted(channel_xml):
            w.write(channel_xml[cid])
        # channels listed somewhere but with no schedule anywhere: keep the name/logo
        for cid in sorted(set(fallback_channel) - found):
            w.write(fallback_channel[cid])
        for chunk in iter(lambda: prog_file.read(1 << 20), ""):
            w.write(chunk)
        w.write("</tv>\n")
    prog_file.close(); os.unlink(prog_file.name)

    missing = sorted(wanted - found)
    print(f"\nMatched {len(found)}/{len(wanted)} ids with programmes. Missing {len(missing)}.")
    with open("missing_ids.txt", "w") as f:
        f.write("\n".join(missing) + "\n")


if __name__ == "__main__":
    main(*sys.argv[1:4])
