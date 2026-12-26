"""Take the Finder marks out of a disk made by "hdiutil makehybrid".

It notes an icon position of -1, -1 on every file. A Mac shows that as Finder information,
and Apple's check of an app's signature fails on any app that carries some. The disk is
changed directly, because opening it for writing hangs on GitHub's Intel Macs.

Usage: clean_disk.py <raw disk file>
"""

import mmap
import struct
import sys

SECTOR = 512
FOLDER, FILE = 1, 2
MARKS = slice(48, 80)  # the Finder information in a folder's or a file's catalog record
LINK = b"slnkrhap"  # belongs to a symbolic link, and a Mac does not show it


def volume(disk) -> int:  # noqa: ANN001
    """Where the HFS+ volume starts."""
    for number in range(1, 64):
        entry = disk[number * SECTOR : (number + 1) * SECTOR]
        if entry[:2] != b"PM":
            break
        if entry[48:80].rstrip(b"\0") == b"Apple_HFS":
            return struct.unpack(">I", entry[8:12])[0] * SECTOR
    return 0


def clean(disk) -> tuple[int, int]:  # noqa: ANN001
    """Clear the marks. Returns how many files and folders there are, and how many were changed."""
    start = volume(disk)
    header = disk[start + 1024 : start + 1536]
    if header[:2] != b"H+":
        raise SystemExit("This is not a Mac disk.")
    block = struct.unpack(">I", header[40:44])[0]
    size, _, _, first, count = struct.unpack(">QIIII", header[272:296])
    if count * block < size:
        raise SystemExit("The list of files is in more than one piece.")
    catalog = start + first * block
    node = struct.unpack(">I", disk[catalog + 24 : catalog + 28])[0]
    long = struct.unpack(">H", disk[catalog + 32 : catalog + 34])[0]
    seen = changed = 0
    while node:
        at = catalog + node * long
        following, _, kind, _, records = struct.unpack(">IIbBH", disk[at : at + 12])
        if kind != -1:
            raise SystemExit("The list of files could not be read.")
        for number in range(records):
            place = at + long - 2 * (number + 1)
            key = at + struct.unpack(">H", disk[place : place + 2])[0]
            record = key + 2 + struct.unpack(">H", disk[key : key + 2])[0]
            if struct.unpack(">H", disk[record : record + 2])[0] not in (FOLDER, FILE):
                continue
            seen += 1
            old = disk[record + MARKS.start : record + MARKS.stop]
            new = (LINK if old[:8] == LINK else b"").ljust(32, b"\0")
            if old != new:
                disk[record + MARKS.start : record + MARKS.stop] = new
                changed += 1
        node = following
    if not seen:
        raise SystemExit("There are no files on this disk.")
    return seen, changed


if __name__ == "__main__":
    with open(sys.argv[1], "r+b") as file, mmap.mmap(file.fileno(), 0) as disk:
        print("%d files and folders, %d cleaned" % clean(disk))
