"""Read and patch FoxPro DBF files in place.

Records are not added or removed. The header, including the last-update
date, is left as it was. Index key fields are the caller's responsibility.
"""
from __future__ import annotations

import hashlib
import shutil
import struct
from datetime import datetime
from pathlib import Path


READ_ONLY_MARKERS = (
    "CSO_12172026",
    "CSO_12022026",
    "CSO_Test_10_31_2026",
)


class DbfError(Exception):
    pass


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def format_num(value: float, width: int, decimals: int) -> str:
    """ASCII numeric the way FoxPro stores it: right aligned, leading minus."""
    text = f"{value:.{decimals}f}"
    if len(text) > width:
        raise DbfError(f"Value {text} does not fit a {width}-character field")
    return text.rjust(width)


def _decode(raw: bytes) -> str:
    return raw.decode("latin-1", errors="replace")


class DbfTable:
    def __init__(self, path: Path):
        self.path = Path(path)
        self.data = bytearray(self.path.read_bytes())
        if len(self.data) < 32:
            raise DbfError(f"{self.path.name} is not a DBF")
        self.nrec = struct.unpack_from("<I", self.data, 4)[0]
        self.hdr = struct.unpack_from("<H", self.data, 8)[0]
        self.rec = struct.unpack_from("<H", self.data, 10)[0]
        self.fields: dict[str, tuple[int, int, str, int]] = {}
        pos = 1
        offset = 32
        while offset < self.hdr and self.data[offset] != 0x0D:
            name = _decode(self.data[offset:offset + 11]).split("\x00", 1)[0].strip()
            ftype = chr(self.data[offset + 11])
            length = self.data[offset + 16]
            decimals = self.data[offset + 17]
            self.fields[name] = (pos, length, ftype, decimals)
            pos += length
            offset += 32
        expected = self.hdr + self.nrec * self.rec
        if len(self.data) < expected:
            raise DbfError(f"{self.path.name} is shorter than its header says")

    def record_offset(self, index: int) -> int:
        return self.hdr + index * self.rec

    def deleted(self, index: int) -> bool:
        return self.data[self.record_offset(index)] == 0x2A

    def get(self, index: int, name: str) -> str:
        pos, length, _ftype, _dec = self.fields[name]
        start = self.record_offset(index) + pos
        return _decode(bytes(self.data[start:start + length]))

    def get_num(self, index: int, name: str) -> float:
        text = self.get(index, name).strip()
        if text in ("", ".", "?"):
            return 0.0
        try:
            return float(text)
        except ValueError:
            return 0.0

    def set_num(self, index: int, name: str, value: float) -> None:
        pos, length, ftype, decimals = self.fields[name]
        if ftype != "N":
            raise DbfError(f"{name} is not numeric")
        encoded = format_num(value, length, decimals).encode("ascii")
        start = self.record_offset(index) + pos
        self.data[start:start + length] = encoded

    def set_date(self, index: int, name: str, yyyymmdd: str) -> None:
        pos, length, ftype, _dec = self.fields[name]
        if ftype != "D" or length != 8:
            raise DbfError(f"{name} is not an 8-character date")
        start = self.record_offset(index) + pos
        self.data[start:start + length] = yyyymmdd.encode("ascii")

    def record_bytes(self, index: int) -> bytes:
        start = self.record_offset(index)
        return bytes(self.data[start:start + self.rec])

    def save(self, path: Path | None = None) -> None:
        target = Path(path) if path else self.path
        # Keep the 3-byte last-update date. It sits at bytes 1-3.
        target.write_bytes(self.data)


def assert_writable(data_dir: Path) -> None:
    text = str(data_dir)
    for marker in READ_ONLY_MARKERS:
        if marker in text:
            raise DbfError(
                f"Refusing to write {data_dir}. That folder is a read-only source copy."
            )


def file_in_use(path: Path) -> str | None:
    """Try an exclusive open. Return a message if another program has the file."""
    try:
        handle = path.open("r+b")
    except PermissionError:
        return (
            f"{path.name} is open in another program (QLAdmin is the usual one). "
            "Close it and run the fix again. Nothing was written."
        )
    except OSError as exc:
        return f"Could not open {path.name}: {exc}. Nothing was written."
    else:
        handle.close()
        return None


def backup_files(files: list[Path], dest: Path) -> dict[str, str]:
    dest.mkdir(parents=True, exist_ok=False)
    hashes: dict[str, str] = {}
    for src in files:
        copied = dest / src.name
        shutil.copy2(src, copied)
        src_hash = sha256_file(src)
        copy_hash = sha256_file(copied)
        if src.stat().st_size != copied.stat().st_size or src_hash != copy_hash:
            raise DbfError(f"Backup of {src.name} did not match. Nothing was written.")
        hashes[src.name] = src_hash
    return hashes


def restore_files(backup_dir: Path, data_dir: Path) -> list[str]:
    assert_writable(data_dir)
    restored = []
    seen: set[str] = set()
    sources = list(backup_dir.glob("*.dbf")) + list(backup_dir.glob("*.DBF"))
    for src in sorted(sources, key=lambda item: item.name.lower()):
        if src.name.lower() in seen:
            continue
        seen.add(src.name.lower())
        target = data_dir / src.name
        message = file_in_use(target) if target.exists() else None
        if message:
            raise DbfError(message)
        shutil.copy2(src, target)
        if sha256_file(target) != sha256_file(src):
            raise DbfError(f"Restore of {src.name} did not match the backup.")
        restored.append(src.name)
    if not restored:
        raise DbfError(f"No DBF files in {backup_dir}")
    return restored


def backup_stamp() -> str:
    return datetime.now().strftime("%Y%m%d_%H%M%S")
