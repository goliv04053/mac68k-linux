"""Disk images for the Mac: the .Disk driver's answers.

Each image file (a raw HFS volume, a DiskCopy 4.2 image or anything with
a header under 512 bytes) becomes one drive in the Mac's drive queue. The
Mac reads and writes it in 512-byte blocks through the .Disk driver the
ROM patches install; mac68k answers its Open, Prime, Control and Status
calls here. The volume is mounted with a disk-inserted event once the
system calls the driver's periodic action, as on a real Mac.

Port of Basilisk II's disk.cpp (GPL-2.0 or later, (C) 1997-2008 Christian
Bauer and the Basilisk II developers).
"""

import os
import struct

# DrvSts record (Inside Macintosh II-128)
dsWriteProt, dsDiskInPlace, dsInstalled = 2, 3, 4
dsQLink, dsQType, dsQDrive, dsQRefNum = 6, 10, 12, 14
dsDriveSize, dsDriveS1 = 18, 20
SIZEOF_DrvSts = 30
hard20 = 1

# parameter blocks and the device control entry
ioTrap, ioVRefNum, csCode, csParam = 6, 22, 26, 28
ioBuffer, ioReqCount, ioActCount, ioPosMode, ioWPosOffset = 32, 36, 40, 44, 46
dCtlFlags, dCtlPosition = 4, 16
aRdCmd = 2

noErr, controlErr, statusErr, readErr, writErr = 0, -17, -18, -19, -20
paramErr, wPrErr, nsDrvErr, offLinErr = -50, -44, -56, -65

DRIVE_QUEUE = 0x308          # DrvQHdr: qFlags, qHead, qTail
SPARE_DRIVES = 4             # disks that can be inserted after boot


def layout(size, head):
    """(first byte of the volume, its length) inside an image file of `size`
    bytes (Basilisk II's FileDiskLayout plus a look at the DiskCopy 4.2
    header and the HFS signature)."""
    if len(head) >= 84 and head[82:84] == b"\x01\x00":     # DiskCopy 4.2
        data, tags = struct.unpack_from(">II", head, 64)
        if 84 + data + tags == size and data % 512 == 0:
            return 84, data
    if size in (419284, 838484):                    # DiskCopy 4.2, 84-byte header
        return 84, (size - 84) & ~0x1FF
    for start in (0, 84, size & 0x1FF):
        if head[start + 1024:start + 1026] in (b"BD", b"H+", b"\xd2\xd7"):
            return start, (size - start) & ~0x1FF
    start = size & 0x1FF
    return start, size - start


def hfs_partition(f):
    """(first byte, length) of the first HFS partition of a disk with an
    Apple partition map (hard disk and CD-ROM images), or None."""
    f.seek(0)
    if f.read(2) != b"ER":
        return None
    for i in range(1, 64):
        f.seek(512 * i)
        entry = f.read(512)
        if entry[:2] != b"PM":
            break
        start, count = struct.unpack_from(">II", entry, 8)
        if entry[48:80].split(b"\0")[0] == b"Apple_HFS":
            return start * 512, count * 512
        if i >= struct.unpack_from(">I", entry, 4)[0]:
            break
    return None


def is_disk_image(path):
    """True if the file holds a Mac volume (HFS, HFS+ or MFS)."""
    try:
        size = os.path.getsize(path)
        if size < 400 * 1024:
            return False
        with open(path, "rb") as f:
            part = hfs_partition(f)
            if part is None:
                f.seek(0)
                part = layout(size, f.read(2048))
            start = part[0]
            f.seek(start + 1024)
            return f.read(2) in (b"BD", b"H+", b"\xd2\xd7")
    except OSError:
        return False


class Drive:
    """One disk image. mode "rw" writes into the file, "ro" is a locked
    disk, and "cow" (the default) lets the Mac write but keeps the changes
    in memory, so the file is never changed: System disks need to write
    (the Clipboard File, the desktop database) even when the user only
    wants to look."""

    def __init__(self, path, mode="cow"):
        self.path = path
        if mode == "rw" and not os.access(path, os.W_OK):
            mode = "ro"
        self.mode = mode
        self.writable = mode != "ro"
        self.changed = {}              # block number -> 512 bytes, for "cow"
        self.f = open(path, "r+b" if mode == "rw" else "rb")
        size = os.fstat(self.f.fileno()).st_size
        part = hfs_partition(self.f)
        if part is None:
            self.f.seek(0)
            part = layout(size, self.f.read(2048))
        self.start, length = part
        self.blocks = length // 512
        self.f.seek(self.start)
        self.bootable = self.f.read(2) == b"LK"      # boot blocks: a startup disk
        self.num = 0
        self.status = 0                # DrvSts address in the Mac
        self.to_mount = False
        self.added = False             # in the drive queue
        self.on_write = None           # called after each write from the Mac

    def read(self, pos, length):
        self.f.seek(self.start + pos)
        data = self.f.read(length)
        if not self.changed:
            return data
        data = bytearray(data)
        for i in range(length // 512):
            blk = self.changed.get(pos // 512 + i)
            if blk is not None:
                data[i * 512:i * 512 + 512] = blk
        return bytes(data)

    def write(self, pos, data):
        if self.mode == "cow":
            for i in range(len(data) // 512):
                self.changed[pos // 512 + i] = bytes(data[i * 512:i * 512 + 512])
        else:
            self.f.seek(self.start + pos)
            self.f.write(data)
            self.f.flush()

    @property
    def name(self):
        """The volume name in the HFS master directory block."""
        self.f.seek(self.start + 1024 + 36)
        b = self.f.read(28)
        return b[1:1 + b[0]].decode("mac_roman", "replace") if b else ""

    def close(self):
        self.f.close()


class DiskDriver:
    """The .Disk driver's routines (DISK_OPEN, DISK_PRIME, DISK_CONTROL,
    DISK_STATUS), for the drives in `drives`."""

    def __init__(self, mac, drives):
        self.mac = mac
        self.drives = drives
        self.acc_run_called = False
        self.spare = []              # DrvSts records for disks inserted later

    @property
    def m(self):
        return self.mac.m

    def _free_drive_number(self, num):
        m = self.m
        used = set()
        e = m.r32(DRIVE_QUEUE + 2)
        while e:
            used.add(m.s16(e - dsQLink + dsQDrive))
            e = m.r32(e)
        while num in used:
            num += 1
        return num

    def _drive(self, vrefnum):
        for d in self.drives:
            if d.status and d.added and d.num == vrefnum:
                return d
        return None

    def open(self, pb, dce):
        from .classic import Regs
        m = self.m
        m.w32(dce + dCtlPosition, 0)
        self.acc_run_called = False
        self.spare = []
        # a status record per drive, and some spares for disks inserted
        # later: allocating memory from an interrupt is not safe
        for _ in range(len(self.drives) + SPARE_DRIVES):
            r = Regs()
            r.d[0] = SIZEOF_DrvSts
            self.mac.execute68k_trap(0xA71E, r)        # NewPtrSysClear
            if r.a[0]:
                self.spare.append(r.a[0])
        for d in self.drives:
            if self.spare:
                self._fill(d, self.spare.pop(0))
                if d.bootable:
                    self._add(d)
        return noErr

    def _fill(self, d, status):
        m = self.m
        d.status = status
        d.added = False
        m.wbytes(status, bytes(SIZEOF_DrvSts))
        m.w16(status + dsQType, hard20)
        m.w8(status + dsInstalled, 1)
        m.w8(status + dsDiskInPlace, 1)                # an inserted removable disk
        m.w8(status + dsWriteProt, 0 if d.writable else 0x80)
        m.w16(status + dsDriveSize, d.blocks & 0xFFFF)
        m.w16(status + dsDriveS1, d.blocks >> 16)
        d.to_mount = True

    def insert(self, drive):
        """Inserts a disk while the Mac runs: it shows up within a second.
        False if there is no free drive left."""
        if not self.spare:
            return False
        self._fill(drive, self.spare.pop(0))
        self.drives.append(drive)
        return True

    def _add(self, d):
        """Puts the drive in the drive queue. A disk that is not a startup
        disk waits until the system has started: the Start Manager would try
        to boot from it, eject it and wait for another disk."""
        from .classic import Regs, DiskRefNum
        d.num = self._free_drive_number(1)
        r = Regs()
        r.d[0] = (d.num << 16) | (DiskRefNum & 0xFFFF)
        r.a[0] = d.status + dsQLink
        self.mac.execute68k_trap(0xA04E, r)            # AddDrive
        d.added = True

    def prime(self, pb, dce):
        m = self.m
        m.w32(pb + ioActCount, 0)
        d = self._drive(m.s16(pb + ioVRefNum))
        if d is None:
            return nsDrvErr
        if not m.r8(d.status + dsDiskInPlace):
            return offLinErr
        buf = m.r32(pb + ioBuffer) & 0xFFFFFF
        length = m.r32(pb + ioReqCount)
        pos = m.r32(dce + dCtlPosition)
        if m.r16(pb + ioPosMode) & 0x100:
            pos = (m.r32(pb + ioWPosOffset) << 32) | m.r32(pb + ioWPosOffset + 4)
        if length & 0x1FF or pos & 0x1FF:
            return paramErr
        if pos + length > d.blocks * 512:
            return readErr
        if m.r16(pb + ioTrap) & 0xFF == aRdCmd:
            data = d.read(pos, length)
            if len(data) != length:
                return readErr
            m.wbytes(buf, data)
        else:
            if not d.writable:
                return wPrErr
            d.write(pos, m.rbytes(buf, length))
            if d.on_write:
                d.on_write()
        m.w32(pb + ioActCount, length)
        m.w32(dce + dCtlPosition, (m.r32(dce + dCtlPosition) + length) & 0xFFFFFFFF)
        return noErr

    def control(self, pb, dce):
        m = self.m
        code = m.r16(pb + csCode)
        if code == 1:                                   # KillIO
            return noErr
        if code == 65:                                  # accRun: mount what is inserted
            self.mount_pending()
            m.w16(dce + dCtlFlags, m.r16(dce + dCtlFlags) & ~0x2000)
            self.acc_run_called = True
            return noErr
        d = self._drive(m.s16(pb + ioVRefNum))
        if d is None:
            return nsDrvErr
        inplace = m.r8(d.status + dsDiskInPlace)
        if code == 5:                                   # verify
            return noErr if inplace else offLinErr
        if code == 6:                                   # format
            return wPrErr if not d.writable else (noErr if inplace else offLinErr)
        if code == 7:                                   # eject
            if inplace:
                m.w8(d.status + dsDiskInPlace, 0)
            return noErr
        if code == 21 or code == 22:                    # drive / disk icon: none of ours yet
            return controlErr
        if code == 23:                                  # drive info
            m.w32(pb + csParam, 0x0201)
            return noErr
        if code == 24:                                  # partition size
            if not inplace:
                return offLinErr
            m.w32(pb + csParam, d.blocks)
            return noErr
        return controlErr

    def status(self, pb, dce):
        m = self.m
        d = self._drive(m.s16(pb + ioVRefNum))
        code = m.r16(pb + csCode)
        if d is None:
            return nsDrvErr
        if code == 8:                                   # drive status
            m.wbytes(pb + csParam, m.rbytes(d.status, 22))
            return noErr
        return statusErr

    def mount_pending(self):
        from .classic import Regs
        for d in self.drives:
            if d.to_mount and d.added:
                r = Regs()
                r.d[0] = d.num
                r.a[0] = 7                              # diskEvt
                self.mac.execute68k_trap(0xA02F, r)    # PostEvent
                d.to_mount = False

    def interrupt(self):
        """Once a second, once the system runs: put the drives in the drive
        queue and mount the disks inserted since."""
        for d in self.drives:
            if d.status and not d.added:
                self._add(d)
        if self.acc_run_called:
            self.mount_pending()
