"""Read every playlist file in a folder (or a single file) into channel entries."""
import os, re

EXTS = (".m3u", ".m3u8")
_ATTR = re.compile(r'([\w-]+)="([^"]*)"')


def find_files(path):
    if os.path.isfile(path):
        return [path]
    files = []
    for root, dirs, names in os.walk(path):
        dirs[:] = sorted(d for d in dirs if not d.startswith("."))
        files += [os.path.join(root, n) for n in sorted(names) if n.lower().endswith(EXTS)]
    return files


def read_entries(path):
    """Return a list of dicts: id, name, logo, file (one per #EXTINF line, across all files)."""
    entries = []
    for f in find_files(path):
        for line in open(f, encoding="utf-8-sig", errors="replace"):
            if not line.startswith("#EXTINF"):
                continue
            head, _, title = line.rstrip("\n").partition('",')
            attrs = dict(_ATTR.findall(line))
            entries.append({
                "id": attrs.get("tvg-id", "").strip(),
                "name": attrs.get("tvg-name", "").strip() or title.strip() or line.rsplit(",", 1)[-1].strip(),
                "logo": attrs.get("tvg-logo", "").strip(),
                "file": os.path.relpath(f, path) if os.path.isdir(path) else os.path.basename(f),
            })
    return entries
