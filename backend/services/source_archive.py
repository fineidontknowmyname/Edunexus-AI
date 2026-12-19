import hashlib
import io
import json
import re
from pathlib import PurePosixPath
from zipfile import BadZipFile, ZIP_STORED, ZipFile, ZipInfo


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


def read_scan(path: str, max_pages: int, max_bytes: int):
    """Read application-generated page archives without extracting archive paths."""
    try:
        with ZipFile(path) as archive:
            manifest_info = archive.getinfo("manifest.json")
            if manifest_info.file_size > 256_000:
                raise ValueError("Scan manifest is too large.")
            manifest = json.loads(archive.read(manifest_info))
            if not isinstance(manifest, list) or not 1 <= len(manifest) <= max_pages:
                raise ValueError("Scan page count is invalid.")
            for index, page in enumerate(manifest, 1):
                name = page["filename"]
                if PurePosixPath(name).suffix.lower() not in {".jpg", ".jpeg", ".png"} or page["page"] != index:
                    raise ValueError("Scan page order or format is invalid.")
                entry = archive.getinfo(page["path"])
                max_bytes -= entry.file_size
                if max_bytes < 0 or entry.file_size != page["size_bytes"]:
                    raise ValueError("Scan page size is invalid.")
                content = archive.read(entry)
                if hashlib.sha256(content).hexdigest() != page["sha256"]:
                    raise ValueError("Scan page checksum did not match.")
                yield name, content
    except (BadZipFile, KeyError, TypeError) as exc:
        raise ValueError("Scan archive is invalid.") from exc
