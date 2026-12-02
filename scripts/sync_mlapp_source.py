"""Update the App Designer source document from the exported bvGUI.m.

The repository keeps both the editable .mlapp and its exported .m form.  This
small utility keeps the App Designer code document synchronized after source
changes, without modifying the appModel/design entry in the .mlapp archive.
"""
from __future__ import annotations

from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile


ROOT = Path(__file__).resolve().parents[1]
MLAPP = ROOT / "bvGUI.mlapp"
SOURCE = ROOT / "bvGUI.m"
TEMP = ROOT / "bvGUI.mlapp.tmp"

DOCUMENT_PREFIX = (
    '<?xml version="1.0" encoding="UTF-8" standalone="no" ?>'
    '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
    '<w:body><w:p><w:pPr><w:pStyle w:val="code"/></w:pPr><w:r><w:t><![CDATA['
)
DOCUMENT_SUFFIX = ']]></w:t></w:r></w:p></w:body></w:document>'


def main() -> None:
    source = SOURCE.read_text(encoding="utf-8")
    document = (DOCUMENT_PREFIX + source + DOCUMENT_SUFFIX).encode("utf-8")
    with ZipFile(MLAPP, "r") as reader, ZipFile(TEMP, "w", ZIP_DEFLATED) as writer:
        for info in reader.infolist():
            data = document if info.filename == "matlab/document.xml" else reader.read(info.filename)
            writer.writestr(info, data)
    TEMP.replace(MLAPP)


if __name__ == "__main__":
    main()
