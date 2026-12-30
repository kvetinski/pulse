#!/usr/bin/env python3
"""Check repository Markdown destinations offline, including images and headings."""

from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path
from urllib.parse import unquote, urlsplit


# The repository uses inline links/images, reference definitions and ATX headings.
# Keep code examples out of both the link list and the heading index.
FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})")
CODE = re.compile(r"(`+)(.+?)\1")
HEADING = re.compile(r"^ {0,3}#{1,6}\s+(.+?)\s*$")
DESTINATION = re.compile(
    r"(?:\]\(\s*|^ {0,3}\[[^\]]+\]:\s*)"
    r"(?:<([^>]+)>|((?:[^\s()]+|\([^()]*\))+))"
)


def parse(text: str) -> tuple[set[str], list[tuple[int, str]]]:
    headings = set()
    links = []
    fence = None
    for number, line in enumerate(text.splitlines(), 1):
        marker = FENCE.match(line)
        if fence:
            if marker and marker[1].startswith(fence) and not line[marker.end():].strip():
                fence = None
            continue
        if marker:
            fence = marker[1]
            continue
        heading = HEADING.match(line)
        if heading:
            title = re.sub(r"\s+#+$", "", heading[1])
            title = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", title)
            slug = re.sub(r"[^\w -]", "", title.lower()).replace(" ", "-")
            anchor = slug
            suffix = 0
            while anchor in headings:
                suffix += 1
                anchor = f"{slug}-{suffix}"
            headings.add(anchor)
        for match in DESTINATION.finditer(CODE.sub("", line)):
            links.append((number, match[1] or match[2]))
    return headings, links


def check(root: Path, tracked: set[Path]) -> list[str]:
    documents = {}
    errors = []
    for name in sorted(tracked):
        if name.suffix.lower() == ".md":
            path = root / name
            if path.is_file():
                documents[name] = parse(path.read_text(encoding="utf-8"))
            else:
                errors.append(f"{name}: missing tracked document")

    for source, (_, links) in documents.items():
        for number, href in links:
            url = urlsplit(href)
            if url.scheme or url.netloc:
                continue  # Includes the local endpoints that require a running demo.
            location = f"{source}:{number}: {href}"
            path = unquote(url.path)
            if path:
                base = root if path.startswith("/") else root / source.parent
                target = (base / path.lstrip("/")).resolve()
                try:
                    name = target.relative_to(root)
                except ValueError:
                    errors.append(f"{location} leaves the repository")
                    continue
                if name not in tracked or not target.is_file():
                    errors.append(f"{location} is missing or untracked")
                    continue
            else:
                name = source
            if url.fragment and name in documents:
                if unquote(url.fragment) not in documents[name][0]:
                    errors.append(f"{location} has no matching heading")
    return errors


if __name__ == "__main__":
    root = Path(__file__).resolve().parents[2]
    files = subprocess.check_output(["git", "ls-files", "-z"], cwd=root)
    tracked = {Path(os.fsdecode(name)) for name in files.split(b"\0") if name}
    failures = check(root, tracked)
    if failures:
        raise SystemExit("\n".join(failures))
    print("Markdown links, images and heading anchors resolve to tracked files")
