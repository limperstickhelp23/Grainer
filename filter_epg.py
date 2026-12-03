#!/usr/bin/env python3
"""Filter XMLTV guides down to the tvg-ids used in an M3U playlist.

Usage: python filter_epg.py playlist.m3u sources.txt epg.xml.gz
Streams each source (never loads a whole guide into memory), keeps only
<channel>/<programme> elements whose id is in the playlist, writes one gzip file.
"""
import gzip, io, re, sys, urllib.request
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
    found, seen_prog = set(), set()
    with gzip.open(out, "wt", encoding="utf-8", compresslevel=9) as w:
        w.write('<?xml version="1.0" encoding="UTF-8"?>\n<tv generator-info-name="epg-filter">\n')
        for url in urls:
            got_here, n_prog = set(), 0
            try:
                for _, el in ET.iterparse(open_source(url), events=("end",)):
                    if el.tag == "channel":
                        cid = el.get("id")
                        if cid in wanted and cid not in found:
                            got_here.add(cid)
                            w.write(ET.tostring(el, encoding="unicode"))
                        el.clear()
                    elif el.tag == "programme":
                        cid = el.get("channel")
                        if cid in got_here:
                            key = (cid, el.get("start"))
                            if key not in seen_prog:
                                seen_prog.add(key); n_prog += 1
                                w.write(ET.tostring(el, encoding="unicode"))
                        el.clear()
            except Exception as e:
                print(f"WARN {url}: {e}", file=sys.stderr)
            found |= got_here
            print(f"{url}: {len(got_here)} channels, {n_prog} programmes")
        w.write("</tv>\n")
    missing = sorted(wanted - found)
    print(f"\nMatched {len(found)}/{len(wanted)} ids. Missing {len(missing)}:")
    with open("missing_ids.txt", "w") as f:
        f.write("\n".join(missing) + "\n")
    print("  (full list in missing_ids.txt)")

if __name__ == "__main__":
    main(*sys.argv[1:4])
