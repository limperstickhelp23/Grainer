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


def load_adult_filter(path):
    """Return a function entry -> matched phrase (or None) using adult_filter.txt."""
    block, allow = [], []
    if os.path.exists(path):
        for line in open(path, encoding="utf-8"):
            kind, _, phrase = line.strip().partition(":")
            if line.lstrip().startswith("#") or not phrase.strip():
                continue
            pat = re.compile(r"(?<![a-z0-9])" + re.escape(phrase.strip().lower()) + r"(?![a-z0-9])")
            (block if kind.strip().lower() == "block" else allow if kind.strip().lower() == "allow" else []).append(
                (phrase.strip(), pat))

    def match(entry):
        text = " | ".join(entry.get(k, "") for k in ("group", "name", "title", "id")).lower()
        text = text.replace(".", " ").replace("_", " ")
        if any(p.search(text) for _, p in allow):
            return None
        return next((w for w, p in block if p.search(text)), None)
    return match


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
                "group": attrs.get("group-title", "").strip(),
                "title": line.rstrip("\n").rsplit('",', 1)[-1].strip() if '",' in line else "",
                "file": os.path.relpath(f, path) if os.path.isdir(path) else os.path.basename(f),
            })
            e = entries[-1]
            # players match EPG by tvg-id, or by channel name when there is none
            e["gid"] = e["id"] or e["name"]
    return entries


def load_skip_groups(path):
    """Return a function entry -> True if its group-title is listed in skip_groups.txt."""
    groups = set()
    if os.path.exists(path):
        for line in open(path, encoding="utf-8"):
            line = line.strip()
            if line and not line.startswith("#"):
                groups.add(line.lower())
    return lambda entry: (entry.get("group") or "").strip().lower() in groups
