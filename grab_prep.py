#!/usr/bin/env python3
"""Build a channel list for the iptv-org/epg grabber, for channels no public guide covers.

Usage: python grab_prep.py grab_needed.txt grab.channels.xml grab_map.tsv

grab_needed.txt comes from the previous build (tvg-id <TAB> name <TAB> group per line).
Each needed channel is matched by call sign or name against the grabber's site lists
(tvtv.us, tvpassport.com, ...) and, through iptv-org's database, its guides.json mapping.
Writes nothing if there is nothing to grab.
"""
import os, sys
from xml.sax.saxutils import escape, quoteattr

import iptv_org, matching

MAX_CHANNELS = 400        # keeps the grab step within a reasonable time


def read_needed(path):
    entries = []
    if not os.path.exists(path):
        return entries
    for line in open(path, encoding="utf-8"):
        parts = line.rstrip("\n").split("\t")
        if parts and parts[0].strip():
            gid = parts[0].strip()
            name = parts[1].strip() if len(parts) > 1 and parts[1].strip() else gid
            entries.append({"id": gid, "gid": gid, "name": name, "group": parts[2] if len(parts) > 2 else ""})
    return entries


def main(needed_path, out_xml, out_map):
    needed = read_needed(needed_path)
    if not needed:
        print("Nothing to grab.")
        return
    index = matching.Index(needed)
    org = iptv_org.IptvOrg()
    site_rank = {s: i for i, s in enumerate(iptv_org.SITES)}

    # candidates per channel: (kind rank, variant rank, site rank, site, site_id, lang, name)
    cands = {}
    for site, site_id, lang, name, xmltv_id in iptv_org.site_channels():
        if lang not in ("en", "fr"):
            continue
        raw = xmltv_id or site_id
        for gid, kind in index.lookup(raw, [name]).items():
            cands.setdefault(gid, []).append(
                (matching.RANK[kind], matching.variant_rank(raw, name), site_rank.get(site, 9), site, site_id, lang,
                 name, raw))

    # channels iptv-org knows: use its guides.json site mapping too
    by_channel = {}
    for g in iptv_org._load("guides.json"):
        if g.get("channel") and g.get("site") in site_rank and g.get("lang") in ("en", "fr"):
            by_channel.setdefault(g["channel"], []).append(g)
    for e in needed:
        if e["gid"] in cands:
            continue
        cid = org.find(e)
        if not cid:
            continue
        for g in by_channel.get(cid, []):
            cands.setdefault(e["gid"], []).append(            # same channel by definition: no ambiguity
                (0, 0 if g.get("feed") in (None, "HD") else 1, site_rank[g["site"]], g["site"], g["site_id"],
                 g["lang"], g.get("site_name") or cid, cid))

    chosen, skipped = {}, []
    for gid, lst in cands.items():
        lst.sort()
        best = lst[0]
        # genuinely different channels tying on name: skip instead of guessing (call signs are specific)
        ties = [c for c in lst if c[:3] == best[:3] and c[3:5] != best[3:5]]
        if ties and best[0] != 0:
            keys = {matching.same_channel_key("", c[6]) for c in [best] + ties}   # site ids are just numbers
            if len(keys) > 1:
                skipped.append(gid)
                continue
        chosen[gid] = best

    # one grab per site channel, shared by every playlist channel that maps to it
    grabs = {}
    for gid, c in sorted(chosen.items()):
        grabs.setdefault((c[3], c[4], c[5], c[6]), []).append(gid)
    grabs = dict(list(grabs.items())[:MAX_CHANNELS])

    with open(out_xml, "w", encoding="utf-8") as f, open(out_map, "w", encoding="utf-8") as m:
        f.write('<?xml version="1.0" encoding="UTF-8"?>\n<channels>\n')
        for n, ((site, site_id, lang, name), gids) in enumerate(grabs.items()):
            token = f"G{n}.grainer"
            f.write(f'  <channel site={quoteattr(site)} lang={quoteattr(lang)} xmltv_id={quoteattr(token)} '
                    f'site_id={quoteattr(site_id)}>{escape(name)}</channel>\n')
            for gid in gids:
                m.write(f"{token}\t{gid}\t{site}\t{name}\n")
        f.write("</channels>\n")
    print(f"Grab list: {len(grabs)} site channels for {sum(len(g) for g in grabs.values())} of "
          f"{len(needed)} needed channels ({len(skipped)} ambiguous, "
          f"{len(needed) - len(chosen) - len(skipped)} not found on any grabber site).")


if __name__ == "__main__":
    main(*sys.argv[1:4])
