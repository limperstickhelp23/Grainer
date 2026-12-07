#!/usr/bin/env python3
"""Rename the grabber's placeholder channel ids (G0.grainer ...) to your playlist's tvg-ids.

Usage: python grab_post.py grabbed_raw.xml grab_map.tsv grabbed.xml
One grabbed channel can serve several playlist channels; its listings are copied to each.
"""
import sys
import xml.etree.ElementTree as ET


def main(raw_path, map_path, out_path):
    targets = {}
    for line in open(map_path, encoding="utf-8"):
        parts = line.rstrip("\n").split("\t")
        if len(parts) >= 2:
            targets.setdefault(parts[0], []).append(parts[1])
    n_chan = n_prog = 0
    with open(out_path, "w", encoding="utf-8") as w:
        w.write('<?xml version="1.0" encoding="UTF-8"?>\n<tv generator-info-name="Grainer grab">\n')
        for _, el in ET.iterparse(raw_path, events=("end",)):
            if el.tag == "channel":
                for gid in targets.get(el.get("id"), []):
                    el.set("id", gid)
                    w.write(ET.tostring(el, encoding="unicode"))
                    n_chan += 1
                el.clear()
            elif el.tag == "programme":
                for gid in targets.get(el.get("channel"), []):
                    el.set("channel", gid)
                    w.write(ET.tostring(el, encoding="unicode"))
                    n_prog += 1
                el.clear()
        w.write("</tv>\n")
    print(f"Grabbed guide: {n_chan} channels, {n_prog} programmes")


if __name__ == "__main__":
    main(*sys.argv[1:4])
