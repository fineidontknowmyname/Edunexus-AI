import hashlib
import io
import json
import re
from pathlib import PurePosixPath
from zipfile import ZIP_STORED, ZipFile, ZipInfo


def pack_scan(pages: list[tuple[str, str, bytes]]) -> bytes:
    """Store each original page verbatim, with a stable order and byte-level provenance."""
    buffer = io.BytesIO()
    manifest = []
    with ZipFile(buffer, "w", compression=ZIP_STORED) as archive:
        for index, (filename, mime_type, content) in enumerate(pages, start=1):
            basename = PurePosixPath(filename.replace("\\", "/")).name
            safe_name = re.sub(r"[^\w.-]", "_", basename).rstrip(".") or "page"
            name = f"pages/{index:04d}-{safe_name}"
            archive.writestr(ZipInfo(name), content)
            manifest.append({
                "page": index,
                "filename": basename,
                "path": name,
                "mime_type": mime_type,
                "size_bytes": len(content),
                "sha256": hashlib.sha256(content).hexdigest(),
            })
        archive.writestr(ZipInfo("manifest.json"), json.dumps(manifest, ensure_ascii=False, indent=2))
    return buffer.getvalue()
