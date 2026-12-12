"""Reproduce the UI manifest from the original bvGUI.mlapp archive."""

import hashlib
import json
import re
import sys
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path


def extract(archive):
    with zipfile.ZipFile(archive) as z:
        source = "".join(ET.fromstring(z.read("matlab/document.xml")).itertext())
    layout = {}
    for line in source.split("function createComponents(app)")[1].splitlines():
        if m := re.search(r"app\.(\w+) = ui(\w+)\(app\.(\w+)", line):
            name, kind, parent = m.groups()
            layout[name] = {"kind": kind, "parent": parent}
        if m := re.search(r"app\.(\w+)\.Position = \[([\d ]+)\]", line):
            rect = list(map(int, m[2].split()))
            if m[1] == "UIFigure":
                size = rect[2:]
            else:
                layout[m[1]]["position"] = rect
        if (m := re.search(r"app\.(\w+)\.(Text|Value|Title) = (.*);", line)) and m[
            3
        ] != "{}":
            layout[m[1]][m[2]] = (
                "\n".join(re.findall("'([^']*)'", m[3])).strip() or m[3] == "true"
            )
        if m := re.search(r"app\.(\w+)\.(\w+) = createCallbackFcn\(app, @(\w+)", line):
            layout[m[1]].setdefault("callbacks", {})[m[2]] = m[3]
    return {
        "source_sha256": hashlib.sha256(source.encode()).hexdigest(),
        "size": size,
        "controls": layout,
    }


if __name__ == "__main__":
    Path("bvgui/layout.json").write_text(
        json.dumps(extract(sys.argv[1]), indent=2) + "\n"
    )
