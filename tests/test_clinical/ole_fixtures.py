"""테스트용 xls(OLE)·xlsx 바이트 생성기. olefile은 읽기만 해서 OLE는 직접 만든다."""

from __future__ import annotations

import io
import struct
import zipfile

OLE_MAGIC = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
BOF, FILEPASS, EOF = 0x0809, 0x002F, 0x000A


def biff(records: list[int]) -> bytes:
    return b"".join(struct.pack("<HH", r, 2) + b"\x00\x00" for r in records)


def make_ole(streams: list[tuple[str, bytes]], storages: tuple[str, ...] = ()) -> bytes:
    """최소 OLE 복합 문서(v3, 512바이트 섹터). 스트림은 4096바이트 이상으로 채워 일반 섹터에 둔다."""
    end, free, fat_sect, nostream = 0xFFFFFFFE, 0xFFFFFFFF, 0xFFFFFFFD, 0xFFFFFFFF
    fat = [fat_sect, end]  # 섹터 0 = FAT, 섹터 1 = 디렉터리
    data_sectors: list[bytes] = []
    entries: list[tuple[str, int, int, int]] = []
    for name, body in streams:
        body = body.ljust(4096, b"\x00")
        body += b"\x00" * (-len(body) % 512)
        start = 2 + len(data_sectors)
        count = len(body) // 512
        fat += [start + i + 1 for i in range(count - 1)] + [end]
        data_sectors += [body[i : i + 512] for i in range(0, len(body), 512)]
        entries.append((name, 2, start, len(body)))
    entries += [(name, 1, 0, 0) for name in storages]

    def dir_entry(
        name: str, kind: int, start: int, size: int, child: int, right: int
    ) -> bytes:
        raw = (name + "\x00").encode("utf-16-le")
        return (
            raw.ljust(64, b"\x00")
            + struct.pack("<HBB", len(raw), kind, 1)
            + struct.pack("<III", nostream, right, child)
            + b"\x00" * 36
            + struct.pack("<IQ", start, size)
        )

    directory = dir_entry("Root Entry", 5, end, 0, 1 if entries else nostream, nostream)
    for i, (name, kind, start, size) in enumerate(entries, start=1):
        right = i + 1 if i < len(entries) else nostream
        directory += dir_entry(name, kind, start, size, nostream, right)
    directory = directory.ljust(512, b"\x00")

    header = (
        OLE_MAGIC
        + b"\x00" * 16
        + struct.pack("<HHHHH", 0x3E, 3, 0xFFFE, 9, 6)
        + b"\x00" * 6
        + struct.pack("<IIIIIIIII", 0, 1, 1, 0, 4096, end, 0, end, 0)
        + struct.pack("<I", 0)
        + struct.pack("<I", free) * 108
    )
    fat_sector = struct.pack(f"<{len(fat)}I", *fat).ljust(512, b"\xff")
    return header + fat_sector + directory + b"".join(data_sectors)


def make_xlsx(workbook_xml: str | None = "<workbook/>") -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", "<Types/>")
        if workbook_xml is not None:
            zf.writestr("xl/workbook.xml", workbook_xml)
    return buf.getvalue()


def set_zip_encrypted_flag(zip_bytes: bytes) -> bytes:
    # zipfile은 쓰기 시 flag_bits를 다시 계산하므로 헤더 바이트를 직접 고친다.
    data = bytearray(zip_bytes)
    for sig, off in ((b"PK\x03\x04", 6), (b"PK\x01\x02", 8)):
        pos = data.find(sig)
        while pos != -1:
            data[pos + off] |= 0x1
            pos = data.find(sig, pos + 4)
    return bytes(data)


def corrupt_crc(xlsx: bytes) -> bytes:
    # 첫 멤버의 압축 데이터 한 바이트를 뒤집는다. zip 구조는 유지되고 CRC만 어긋난다.
    pos = 30 + len(b"[Content_Types].xml") + 2
    return xlsx[:pos] + bytes([xlsx[pos] ^ 0xFF]) + xlsx[pos + 1 :]
