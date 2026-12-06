"""A Mac Classic booting the user's own ROM, without hardware.

The approach and the ROM patches are Basilisk II's (rom_patches.cpp,
emul_op.cpp, timer.cpp; GPL-2.0 or later, (C) 1997-2008 Christian Bauer
and the Basilisk II developers), ported to Python: the patches skip the
hardware tests and put EMUL_OP opcodes where the ROM would touch the VIA,
the clock chip, the disk controllers or the Time Manager hardware. The CPU
stops at each one and this module answers it.

Memory map, 24-bit like the real machine:

    000000-3FFFFF  RAM (4 MB); the screen is the last 22 KB but one page
    400000-47FFFF  the user's ROM, read-only
    everything else: nothing, reads give 0 and writes vanish (where the
    real Mac has its I/O chips)

Time is the CPU's own clock (7.8336 MHz), not the wall clock: the 60 Hz
interrupt, Ticks, Microseconds and the Time Manager all follow the cycles
run. A boot is therefore the same every time, which the tests rely on.
"""

import struct
import time

from . import drivers, rsrcpatch, toolbox
from .disks import DiskDriver, Drive
from .machine import CPU_68000, Machine, MachineError

ROM_BASE = 0x400000
RAM_SIZE = 0x400000
CLOCK_HZ = 7833600
TICK_CYCLES = CLOCK_HZ // 60            # one 60 Hz interrupt

# where the screen ends up on a 4 MB Classic: ScrnBase = top of RAM - 0x5900
SCREEN_W, SCREEN_H, SCREEN_ROWBYTES = 512, 342, 64

# EMUL_OP opcodes (Basilisk II's emul_op.h)
EXEC_RETURN = 0x7100
OPS = {
    0x7100: "EXEC_RETURN", 0x7101: "BREAK", 0x7102: "SHUTDOWN", 0x7103: "RESET",
    0x7104: "CLKNOMEM", 0x7105: "READ_XPRAM", 0x7106: "READ_XPRAM2",
    0x7107: "PATCH_BOOT_GLOBS", 0x7108: "FIX_BOOTSTACK", 0x7109: "FIX_MEMSIZE",
    0x710A: "INSTALL_DRIVERS", 0x710B: "SERD",
    0x710C: "SONY_OPEN", 0x710D: "SONY_PRIME", 0x710E: "SONY_CONTROL", 0x710F: "SONY_STATUS",
    0x7110: "DISK_OPEN", 0x7111: "DISK_PRIME", 0x7112: "DISK_CONTROL", 0x7113: "DISK_STATUS",
    0x7114: "CDROM_OPEN", 0x7115: "CDROM_PRIME", 0x7116: "CDROM_CONTROL", 0x7117: "CDROM_STATUS",
    0x7118: "VIDEO_OPEN", 0x7119: "VIDEO_CONTROL", 0x711A: "VIDEO_STATUS",
    0x711B: "SERIAL_OPEN", 0x711C: "SERIAL_PRIME", 0x711D: "SERIAL_CONTROL",
    0x711E: "SERIAL_STATUS", 0x711F: "SERIAL_CLOSE",
    0x7120: "ETHER_OPEN", 0x7121: "ETHER_CONTROL", 0x7122: "ETHER_READ_PACKET",
    0x7123: "ADBOP", 0x7124: "INSTIME", 0x7125: "RMVTIME", 0x7126: "PRIMETIME",
    0x7127: "MICROSECONDS", 0x7128: "SCSI_DISPATCH", 0x7129: "IRQ",
    0x712A: "PUT_SCRAP", 0x712B: "GET_SCRAP", 0x712C: "CHECKLOAD", 0x712D: "AUDIO",
    0x712E: "EXTFS_COMM", 0x712F: "EXTFS_HFS", 0x7130: "BLOCK_MOVE",
    0x7131: "SOUNDIN_OPEN", 0x7132: "SOUNDIN_PRIME", 0x7133: "SOUNDIN_CONTROL",
    0x7134: "SOUNDIN_STATUS", 0x7135: "SOUNDIN_CLOSE",
    0x7136: "DEBUGUTIL", 0x7137: "IDLE_TIME", 0x7138: "SUSPEND",
    0x7180: "LAUNCH_CHECK", 0x7181: "LAUNCH_FAILED",   # mac68k's own, not Basilisk II's
    0x7182: "MENUSELECT_CHECK",
}
OP = {name: code for code, name in OPS.items()}

NOP, RTS, JMP, JMP_A0, JSR_A0 = 0x4E71, 0x4E75, 0x4EF9, 0x4ED0, 0x4E90

# Mac OS error codes and structure offsets (Inside Macintosh)
noErr, openErr, paramErr, nsDrvErr = 0, -23, -50, -56
ioNamePtr, ioVRefNum, csCode = 18, 22, 26
dCtlDriver, dCtlFlags, dCtlQHdr, dCtlPosition = 0, 4, 6, 16
qType = 4
tmAddr, tmCount, tmWakeUp = 6, 10, 14
DiskRefNum = -63
DiskDriverFlags = 0x6F04

# offsets in the Classic ROM (version $0276) where the drivers go
SONY_OFFSET = 0x34680
SERD_OFFSET = 0x31BAE
# mac68k's own code in the space the old .Sony driver leaves free
LAUNCH_STUB = SONY_OFFSET + 0xE00       # SystemTask patch that launches the app
LAUNCH_PB = SONY_OFFSET + 0xE20         # Launch's parameter block, then the path
LAUNCH_NAME = SONY_OFFSET + 0xE30
MENU_STUB = SONY_OFFSET + 0xE80        # MenuSelect patch: a menu chosen on the GNOME side
CALL_STUB = SONY_OFFSET + 0xEC0         # a trap and EXEC_RETURN, for toolbox.call
SCRATCH = SONY_OFFSET + 0xF00           # 256 bytes for arguments of Toolbox calls
SystemTask, MenuSelect = 0xA9B4, 0xA93D
CurApName, FinderName, VCBQHdr = 0x910, 0x2E0, 0x356

# seconds from 1 Jan 1904 (the Mac's epoch) to 1 Jan 1970
MAC_EPOCH = 2082844800


def s32(v):
    v &= 0xFFFFFFFF
    return v - 0x100000000 if v & 0x80000000 else v


class Regs:
    """The registers an EMUL_OP handler sees and changes (Basilisk II's
    M68kRegisters): they are written back when the handler returns."""

    def __init__(self, m=None):
        if m is None:
            self.d = [0] * 8
            self.a = [0] * 8
            self.sr = 0
        else:
            self.d = [m.d(i) for i in range(8)]
            self.a = [m.a(i) for i in range(8)]
            self.sr = m.sr

    def store(self, m):
        for i in range(8):
            m.set_d(i, self.d[i])
        for i in range(8):
            m.set_a(i, self.a[i])


class BootError(MachineError):
    pass


def patch_rom(rom_bytes):
    """The ROM image with Basilisk II's patches for the Classic family
    (patch_rom_classic). Returns (patched bytes, offsets of the routines
    INSTALL_DRIVERS installs)."""
    r = bytearray(rom_bytes)

    def words(ofs, *ws):
        for w in ws:
            struct.pack_into(">H", r, ofs, w)
            ofs += 2
        return ofs

    words(0x1C40, 0x601E)                       # don't jump into the debugger (VIA line)
    words(0x1C6C, 0x7C00)                       # don't complain about the ROM checksum
    words(0x50, NOP, NOP)                       # don't initialise the IWM
    words(0x6A, NOP, NOP)                       # skip the startup sound
    words(0x3364, NOP)                          # don't loop in ADB init
    words(0xA2C0, OP["CLKNOMEM"], 0x4ED5)       # clock chip and PRAM: ours; jmp (a5)
    words(0x11E, NOP, NOP)                      # skip the main memory test
    words(0x36CAA, OP["INSTALL_DRIVERS"], RTS)  # no .Sound driver; install ours
    words(0xD5A, 0x601E)                        # don't look for SCSI devices

    so = SONY_OFFSET
    r[so:so + len(drivers.sony_driver)] = drivers.sony_driver
    r[so + 0x100:so + 0x100 + len(drivers.disk_driver)] = drivers.disk_driver
    r[so + 0x200:so + 0x200 + len(drivers.cdrom_driver)] = drivers.cdrom_driver
    # Basilisk II copies drive icons to so+0x400..0xBFF; ours stay blank for now
    r[so + 0x400:so + 0xC00] = bytes(0x800)

    sd = SERD_OFFSET
    words(sd + 12, OP["SERD"], RTS)
    for i, drv in enumerate((drivers.ain_driver, drivers.aout_driver,
                             drivers.bin_driver, drivers.bout_driver)):
        r[sd + 0x100 * (i + 1):sd + 0x100 * (i + 1) + len(drv)] = drv

    r[0x3880:0x3880 + len(drivers.adbop_patch)] = drivers.adbop_patch

    # Time Manager
    words(0x1A95C, OP["INSTIME"], RTS)
    words(0x1A96A, 0x40E7, 0x007C, 0x0700, OP["RMVTIME"], 0x46DF, RTS)
    ofs = words(0x1A984, 0x40E7, 0x007C, 0x0700, OP["PRIMETIME"], 0x46DF, RTS)
    microseconds = ofs
    ofs = words(ofs, OP["MICROSECONDS"], RTS)
    debugutil = ofs
    words(ofs, OP["DEBUGUTIL"], RTS)

    words(0x1A206, OP["SCSI_DISPATCH"], 0x2E49, JMP_A0)   # move.l a1,a7; jmp (a0)

    # vCheckLoad: lets us look at each resource as it is loaded
    target = ROM_BASE + so + 0x300
    words(0xE740, JMP, target >> 16, target & 0xFFFF)
    words(so + 0x300, 0x2F03, 0x2078, 0x07F0, JSR_A0, 0x221F, OP["CHECKLOAD"], RTS)

    # PutScrap (installed by INSTALL_DRIVERS)
    base = ROM_BASE + 0x12794
    put_scrap = so + 0xC00
    words(put_scrap, OP["PUT_SCRAP"], JMP, base >> 16, base & 0xFFFF)

    # VIA interrupt: level 1 goes straight to the 60 Hz handler, which asks us
    words(0x2B3A, 0x5888, 0x5888, NOP, NOP, NOP, NOP, NOP, NOP, NOP)
    words(0x2BE4, NOP, NOP, OP["IRQ"], 0x4A80, 0x67F4)

    return bytes(r), {"microseconds": microseconds, "debugutil": debugutil,
                      "put_scrap": put_scrap}


def default_xpram():
    """Basilisk II's defaults for a fresh PRAM (main.cpp)."""
    x = bytearray(256)
    x[0x0C:0x10] = b"NuMc"
    x[0x01] = 0x80
    x[0x10:0x18] = bytes((0xA8, 0x00, 0x00, 0x22, 0xCC, 0x0A, 0xCC, 0x0A))
    x[0x1C:0x20] = bytes((0x00, 0x02, 0x63, 0x00))
    x[0x08:0x0C] = bytes((0x13, 0x88, 0x00, 0xCC))
    x[0x76], x[0x77] = 0x00, 0x01
    x[0x56:0x5A] = b"B2" + bytes((0x80, 0))    # video: 1 bit
    return x


class Classic:
    """A Mac Classic: CPU, RAM, the patched ROM and the answers to its
    EMUL_OPs. `disks` are disk image files, one drive each (`disk_mode`:
    see disks.Drive). `rom_disk` boots the System 6.0.3 inside the Classic's
    ROM; by default it does unless one of the disks is a startup disk.
    `folders` are Linux folders, each a disk whose changes go back to the
    folder (hfsfolder.py). `launch` is the full Mac path of an application ("Disk:Folder:App"):
    it is opened as soon as its disk is mounted, and `app_quit` turns True
    when it quits."""

    def __init__(self, rom, rom_disk=None, clock=None, disks=(), disk_mode="cow", launch=None,
                 folders=(), documents=()):
        if rom.family != "classic" or not rom.intact:
            raise BootError("esta ROM não é de um Mac SE/Classic intacto")
        self.rom = rom
        self.m = m = Machine(CPU_68000, stubs=False)
        data, self.ofs = patch_rom(rom.data)
        # disk images, served by the .Disk driver (disks.py)
        self.drives = [Drive(p, disk_mode) for p in disks]
        self.folders = []                # Linux folders as disks (hfsfolder.py)
        for path in folders:
            self.drives.append(self._folder_drive(path))
        self.disk = DiskDriver(self, self.drives)
        if rom_disk is None:                # the ROM's System unless a disk has one
            rom_disk = not any(d.bootable for d in self.drives)
        self.rom_disk = rom_disk
        if rom_disk:
            data = data[:0x3F83C] + struct.pack(">H", NOP) + data[0x3F83E:]
        self.launch = launch
        self.documents = list(documents)  # Mac paths the program opens, as from the Finder
        self.launch_state = None         # None, "hooked", "launched", "quit", "failed"
        self.launch_error = 0
        self.app_icon = None             # the launched program's ICN#, once it runs
        self.doc_icons = {}              # and its documents' (type -> ICN#)
        self.menu_choice = None
        self.menu_choice_at = 0
        self.menu_return = None
        if launch is not None:
            data = self._launch_stub(data, launch)
        m.mv[ROM_BASE:ROM_BASE + len(data)] = data
        m.set_readonly(ROM_BASE, 0x1000000)        # the ROM and the empty I/O space
        self.xpram = default_xpram()
        # wall clock at boot, as Mac seconds (local time); fixed for tests
        if clock is None:
            t = time.time()
            clock = int(t) + MAC_EPOCH + time.localtime(t).tm_gmtoff
        self.boot_clock = clock
        self.timers = {}                 # TMTask address -> wakeup, in cycles
        self.pending_60hz = False
        self.next_tick = TICK_CYCLES
        self.depth = 0
        self.log = []                    # (cycles, op name) of unusual EMUL_OPs
        self.unhandled = {}
        # ADB: a mouse at address 3 and an extended keyboard at 2
        self.mouse_reg3 = [0x63, 0x01]
        self.key_reg2 = [0xFF, 0xFF]
        self.key_reg3 = [0x62, 0x05]
        self.mouse_pos = None            # (h, v) to put in low memory
        self.mouse_at = None             # where the mouse was last put
        self.mouse_buttons = []          # button changes waiting: True = down
        self.mouse_down = False
        self.keys = []                   # ADB key codes waiting (bit 7 = released)
        self.keys_down = set()
        self.pending_adb = False
        self.ticks_60 = 0
        self.reset()

    # -- the machine ------------------------------------------------------------------------
    def reset(self):
        m = self.m
        m.sr = 0x2700
        m.set_a(7, 0x2000)
        m.pc = ROM_BASE + 0x2A

    @property
    def started(self):
        """Basilisk II's HasMacStarted(): the warm start flag in low memory."""
        return self.m.r32(0xCFC) == 0x574C5343          # 'WLSC'

    @property
    def now_us(self):
        return self.m.cycles * 1000000 // CLOCK_HZ

    def _clock(self):
        m = self.m
        while m.cycles >= self.next_tick:
            self.next_tick += TICK_CYCLES
            if self.started:
                self.pending_60hz = True
                m.irq(1)

    def run(self, cycles):
        """Runs about `cycles` CPU cycles, answering EMUL_OPs on the way."""
        end = self.m.cycles + cycles
        while self.m.cycles < end:
            self._slice(min(end, self.next_tick) - self.m.cycles)

    def _slice(self, budget):
        why, x = self.m.run(max(budget, 1))
        if why == "emul":
            if x == EXEC_RETURN and self.depth:
                return True
            self.emul_op(x)
        elif why == "stub":
            raise BootError("parada inesperada em %06X" % x)
        self._clock()
        return False

    def run_nested(self):
        """Runs the Mac from its PC until it reaches an EXEC_RETURN."""
        self._run_nested()

    def _run_nested(self):
        self.depth += 1
        try:
            for _ in range(10_000_000):
                if self._slice(20000):
                    return
            raise BootError("a chamada ao Mac não voltou")
        finally:
            self.depth -= 1

    def execute68k_trap(self, trap, r):
        """Runs one A-line trap in the Mac with the registers in `r`
        (Basilisk II's Execute68kTrap); `r` comes back with the results."""
        m = self.m
        oldpc = m.pc
        for i in range(8):
            m.set_d(i, r.d[i])
        for i in range(7):
            m.set_a(i, r.a[i])
        sp = m.sp - 2
        m.w16(sp, EXEC_RETURN)
        sp -= 2
        m.w16(sp, trap)
        m.sp = sp
        m.pc = sp
        self._run_nested()
        m.sp = m.sp + 4
        m.pc = oldpc
        got = Regs(m)
        r.d, r.a[:7] = got.d, got.a[:7]
        return r

    def execute68k(self, addr, r):
        """Calls a 68k routine (Basilisk II's Execute68k)."""
        m = self.m
        oldpc = m.pc
        for i in range(8):
            m.set_d(i, r.d[i])
        for i in range(7):
            m.set_a(i, r.a[i])
        sp = m.sp - 2
        m.w16(sp, EXEC_RETURN)
        sp -= 4
        m.w32(sp, sp + 4)
        m.sp = sp
        m.pc = addr
        self._run_nested()
        m.sp = m.sp + 2
        m.pc = oldpc
        got = Regs(m)
        r.d, r.a[:7] = got.d, got.a[:7]
        return r

    # -- EMUL_OPs ---------------------------------------------------------------------------
    def emul_op(self, op):
        name = OPS.get(op, "%04X" % op)
        handler = getattr(self, "op_" + name.lower(), None)
        r = Regs(self.m)
        if handler is None:
            self.unhandled[name] = self.unhandled.get(name, 0) + 1
            r.d[0] = 0
        else:
            handler(r)
        r.store(self.m)

    def op_clknomem(self, r):
        """The clock chip: PRAM, XPRAM and the seconds counter."""
        d1 = r.d[1]
        is_read = bool(d1 & 0x80)
        if (d1 & 0x78) == 0x38:                       # XPRAM
            reg = ((d1 << 5) & 0xE0) | ((d1 >> 10) & 0x1F)
            if is_read:
                v = self.xpram[reg]
                if reg == 0x08:
                    v &= 0xF8
                elif reg == 0x8A:
                    v |= 0x05
                elif reg in (0xE0, 0xE1, 0xE2, 0xE3) and not (self.xpram[0xE0] or self.xpram[0xE1]):
                    v = {0xE0: 0x00, 0xE1: 0xF1, 0xE2: 0x00, 0xE3: 0x0A}[reg]
                r.d[2] = v
            else:
                self.xpram[reg] = r.d[2] & 0xFF
        else:
            reg = (d1 >> 2) & 0x1F
            if reg >= 0x10 or 0x08 <= reg < 0x0C:
                if is_read:
                    r.d[2] = self.xpram[reg]
                else:
                    self.xpram[reg] = r.d[2] & 0xFF
            elif reg < 0x08 and is_read:
                t = self.date_time()
                r.d[2] = (t >> (8 * (reg & 3))) & 0xFF
        r.d[0] = 0
        r.d[1] = r.d[2]

    def date_time(self):
        """The Mac's clock (seconds since 1904, local time)."""
        return (self.boot_clock + self.m.cycles // CLOCK_HZ) & 0xFFFFFFFF

    def op_install_drivers(self, r):
        pb = r.a[0]
        m = self.m
        t = Regs()
        t.a[0], t.d[0] = ROM_BASE + self.ofs["microseconds"], 0xA093
        self.execute68k_trap(0xA247, t)               # SetOSTrapAddress
        t = Regs()
        t.a[0], t.d[0] = ROM_BASE + self.ofs["debugutil"], 0xA08D
        self.execute68k_trap(0xA247, t)
        # our disk driver, for disk images
        drv = ROM_BASE + SONY_OFFSET + 0x100
        t = Regs()
        t.a[0], t.d[0] = drv, DiskRefNum & 0xFFFFFFFF
        self.execute68k_trap(0xA43D, t)               # DrvrInstallRsrvMem
        utab = m.r32(0x11C)
        t.a[0] = m.r32(utab + (~DiskRefNum) * 4)
        self.execute68k_trap(0xA029, t)               # HLock
        dce = m.r32(t.a[0])
        m.w32(dce + dCtlDriver, drv)
        m.w16(dce + dCtlFlags, DiskDriverFlags)
        m.w32(pb + ioNamePtr, drv + 0x12)
        t = Regs()
        t.a[0] = pb
        self.execute68k_trap(0xA000, t)               # Open
        t = Regs()
        t.d[0], t.a[0] = 0xA9FE, ROM_BASE + self.ofs["put_scrap"]
        self.execute68k_trap(0xA647, t)               # SetToolTrap(PutScrap)

    def op_serd(self, r):
        m = self.m
        flags = (drivers.ain_driver, drivers.aout_driver, drivers.bin_driver, drivers.bout_driver)
        for i, refnum in enumerate((-6, -7, -8, -9)):
            drv = ROM_BASE + SERD_OFFSET + 0x100 * (i + 1)
            t = Regs()
            t.d[0], t.a[0] = refnum & 0xFFFFFFFF, drv
            self.execute68k_trap(0xA53D, t)           # DrvrInstallRsrvMem
            self.execute68k_trap(0xA029, t)           # HLock
            dce = m.r32(t.a[0])
            m.w32(dce + dCtlDriver, drv)
            m.w16(dce + dCtlFlags, (flags[i][0] << 8) | flags[i][1])
            m.w16(dce + dCtlQHdr, 9)                  # version number

    # serial ports: none yet. The input sides open (they do nothing), the
    # output sides answer openErr, as Basilisk II does for a missing port.
    def op_serial_open(self, r):
        r.d[0] = noErr if r.d[0] in (0, 2) else openErr & 0xFFFFFFFF

    def op_serial_prime(self, r):
        r.d[0] = openErr & 0xFFFFFFFF

    def op_serial_control(self, r):
        r.d[0] = noErr

    def op_serial_status(self, r):
        r.d[0] = noErr

    def op_serial_close(self, r):
        r.d[0] = noErr

    # floppy (.Sony): no drives; disk images go through .Disk
    def op_sony_open(self, r):
        m, dce = self.m, r.a[1]
        m.w32(dce + dCtlPosition, 0)
        m.w16(dce + dCtlQHdr, (m.r16(dce + dCtlQHdr) & 0xFF00) | 3)
        utab = m.r32(0x11C)
        m.w32(utab + 4, m.r32(utab + 16))            # also as refnum -2 (HD20)
        m.w32(0x134, 0xDEADBEEF)                     # fake SonyVars
        m.w16(0x142, 0)                              # DskErr
        r.d[0] = noErr

    # -- opening an application without the Finder -----------------------------------------
    @staticmethod
    def _launch_stub(data, path):
        folder, _, app = path.rpartition(":")
        name = app.encode("mac_roman")
        if not folder or not 0 < len(name) < 32:
            raise BootError("caminho de aplicativo inválido: %r" % path)
        code = struct.pack(">HHHHHH", OP["LAUNCH_CHECK"],
                           0x4A80,            # tst.l   d0
                           0x6704,            # beq.s   +4
                           0xA9F2,            # _Launch: returns only on an error
                           OP["LAUNCH_FAILED"],
                           JMP) + bytes(4)    # jmp     the original SystemTask
        pb = struct.pack(">IH", ROM_BASE + LAUNCH_NAME, 0)
        menu = struct.pack(">HHHHHHH", OP["MENUSELECT_CHECK"],
                           0x4A80,             # tst.l   d0
                           0x6706,             # beq.s   +6
                           0x205F,             # movea.l (a7)+, a0
                           0x588F,             # addq.l  #4, a7: the Point argument
                           0x4ED0,             # jmp     (a0): the result is in place
                           JMP) + bytes(4)     # jmp     the original MenuSelect
        data = bytearray(data)
        data[MENU_STUB:MENU_STUB + len(menu)] = menu
        data[LAUNCH_STUB:LAUNCH_STUB + len(code)] = code
        data[LAUNCH_PB:LAUNCH_PB + len(pb)] = pb
        data[LAUNCH_NAME:LAUNCH_NAME + 1 + len(name)] = bytes([len(name)]) + name
        return bytes(data)

    @property
    def app_name(self):
        """CurApName: the application running now."""
        m = self.m
        n = m.r8(CurApName)
        return bytes(m.rbytes(CurApName + 1, min(n, 31))).decode("mac_roman", "replace")

    def volumes(self):
        """Names of the mounted volumes."""
        m, names = self.m, []
        vcb = m.r32(VCBQHdr + 2)
        while vcb:
            names.append(bytes(m.rbytes(vcb + 45, min(m.r8(vcb + 44), 27))).decode("mac_roman", "replace"))
            vcb = m.r32(vcb)
        return names

    def _hook_launch(self):
        """Once the shell (the Finder) runs, routes SystemTask through the
        launch stub: the Mac calls it from the application, the right place
        to call _Launch."""
        m = self.m
        n = m.r8(FinderName)
        shell = bytes(m.rbytes(FinderName + 1, min(n, 15))).decode("mac_roman", "replace")
        if not n or self.app_name != shell:
            return
        entry = 0xE00 + (SystemTask & 0x1FF) * 4
        orig = m.r32(entry)
        m.mv[ROM_BASE + LAUNCH_STUB + 12:ROM_BASE + LAUNCH_STUB + 16] = struct.pack(">I", orig)
        m.w32(entry, ROM_BASE + LAUNCH_STUB)
        entry = 0xE00 + (MenuSelect & 0x1FF) * 4
        m.mv[ROM_BASE + MENU_STUB + 14:ROM_BASE + MENU_STUB + 18] = struct.pack(">I", m.r32(entry))
        m.w32(entry, ROM_BASE + MENU_STUB)
        self.shell = shell
        self.launch_state = "hooked"

    def op_launch_check(self, r):
        r.d[0] = 0
        if self.launch_state == "launched" and self.app_icon is None \
                and self.app_name != self.shell and toolbox.windows(self.m):
            try:
                icons = toolbox.bundle_icons(self)
            except BootError:
                icons = {}
            self.app_icon = icons.pop(b"APPL", b"")
            self.doc_icons = icons
            return
        if self.launch_state == "hooked":
            mounted = self.volumes()
            if all(p.split(":")[0] in mounted for p in [self.launch] + self.documents):
                err = self._prepare_launch()
                if err:
                    self.launch_state, self.launch_error = "failed", err
                    self.log.append((self.m.cycles, "%s: erro %d" % (self.launch, err)))
                    return
                r.d[0] = 1
                r.a[0] = ROM_BASE + LAUNCH_PB
                self.launch_state = "launched"
                self.log.append((self.m.cycles, "Launch %s" % self.launch))

    def scratch(self, n):
        """A few bytes the Mac can read, for Toolbox call arguments."""
        assert n <= 256
        return ROM_BASE + SCRATCH

    def choose_menu(self, menu_id, item):
        """Chooses a menu item as if picked from the Mac's menu bar: a click
        on the menu's title makes the program call MenuSelect, and the
        patched MenuSelect answers the item at once, without pulling the
        menu down. False if the program has no such menu."""
        left = toolbox.menu_left(self.m, menu_id)
        if left is None:
            return False
        self.menu_choice = ((menu_id & 0xFFFF) << 16) | (item & 0xFFFF)
        self.menu_choice_at = self.m.cycles
        self.menu_return = self.mouse_at
        self.move_mouse(left + 4, 2)
        self.press_mouse(True)
        return True

    def op_menuselect_check(self, r):
        r.d[0] = 0
        choice = self.menu_choice
        if choice is None:
            return
        self.menu_choice = None
        self.press_mouse(False)
        if self.menu_return is not None:
            self.move_mouse(*self.menu_return)
        if self.m.cycles - self.menu_choice_at > 2 * CLOCK_HZ:
            return                                      # too late: a real click
        self.m.w32(self.m.sp + 8, choice)
        r.d[0] = 1

    def _check_quit(self):
        if self.launch_state == "launched" and self.app_name == self.shell:
            self.launch_state = "quit"
            self.log.append((self.m.cycles, "%s fechou" % self.launch))

    def _prepare_launch(self):
        """Makes the application's folder the default directory (as the
        Finder does: the program looks for its files there) and checks that
        the application is there, since a failed _Launch stops the Mac with
        a system alert. Runs in the application's context. Returns an OSErr."""
        m = self.m
        folder, _, app = self.launch.rpartition(":")
        t = Regs()
        t.d[0] = 128 + 256
        self.execute68k_trap(0xA31E, t)                 # NewPtrClear
        pb = t.a[0]
        if not pb:
            return -108                                 # memFullErr
        try:
            name = (folder + ":").encode("mac_roman")[:255]
            m.wbytes(pb + 128, bytes([len(name)]) + name)
            m.w32(pb + ioNamePtr, pb + 128)
            err = self._trap_err(0xA215, pb)            # _HSetVol
            if err:
                return err
            name = app.encode("mac_roman")
            m.wbytes(pb, bytes(128))
            m.wbytes(pb + 128, bytes([len(name)]) + name)
            m.w32(pb + ioNamePtr, pb + 128)
            err = self._trap_err(0xA00C, pb)            # _GetFileInfo
            if not err and m.r32(pb + 32) != 0x4150504C:   # fdType 'APPL'
                err = -192                              # resNotFound: not an application
            if not err and self.documents:
                err = self._app_files(pb)
            return err
        finally:
            t = Regs()
            t.a[0] = pb
            self.execute68k_trap(0xA01F, t)             # DisposePtr

    def _app_files(self, pb):
        """The documents to open, in the Finder information the program
        reads with CountAppFiles/GetAppFiles (Inside Macintosh II-55):
        message (0 = open), count, then for each document a working
        directory for its folder, its type, a version number and its name
        (padded to an even length). The handle is in the system heap, so
        it outlives _Launch's new application heap."""
        m = self.m
        files = []
        for path in self.documents:
            folder, _, name = path.rpartition(":")
            if not folder or not 0 < len(name) < 32:
                return -37                              # bdNamErr
            m.wbytes(pb, bytes(128))
            folder_name = (folder + ":").encode("mac_roman")[:255]
            m.wbytes(pb + 128, bytes([len(folder_name)]) + folder_name)
            m.w32(pb + ioNamePtr, pb + 128)
            m.w32(pb + 28, 0x4552494B)                  # ioWDProcID 'ERIK', as the Finder
            t = Regs()
            t.a[0], t.d[0] = pb, 1                      # _OpenWD
            self.execute68k_trap(0xA260, t)
            err = ((t.d[0] & 0xFFFF) ^ 0x8000) - 0x8000
            if err:
                return err
            wd = m.r16(pb + ioVRefNum)
            mac_name = name.encode("mac_roman")
            m.wbytes(pb, bytes(128))
            m.wbytes(pb + 128, bytes([len(mac_name)]) + mac_name)
            m.w32(pb + ioNamePtr, pb + 128)
            m.w16(pb + ioVRefNum, wd)
            err = self._trap_err(0xA00C, pb)            # _GetFileInfo
            if err:
                return err
            entry = struct.pack(">HIH", wd, m.r32(pb + 32), 0) + bytes([len(mac_name)]) + mac_name
            files.append(entry + bytes(len(entry) & 1))
        data = struct.pack(">HH", 0, len(files)) + b"".join(files)
        t = Regs()
        t.d[0] = len(data)
        self.execute68k_trap(0xA522, t)                 # NewHandleSys
        if not t.a[0]:
            return -108
        m.wbytes(m.r32(t.a[0]) & 0xFFFFFF, data)
        old = m.r32(0xAEC)                              # AppParmHandle
        m.w32(0xAEC, t.a[0])
        if old:
            t = Regs()
            t.a[0] = old
            self.execute68k_trap(0xA023, t)             # DisposeHandle
        return 0

    def _trap_err(self, trap, pb):
        t = Regs()
        t.a[0] = pb
        self.execute68k_trap(trap, t)
        return ((t.d[0] & 0xFFFF) ^ 0x8000) - 0x8000

    def op_launch_failed(self, r):
        self.launch_state = "failed"
        self.launch_error = ((r.d[0] & 0xFFFF) ^ 0x8000) - 0x8000      # an OSErr
        self.log.append((self.m.cycles, "Launch %s: erro %d" % (self.launch, self.launch_error)))

    @property
    def app_quit(self):
        return self.launch_state == "quit"

    def _folder_drive(self, path):
        from .hfsfolder import FolderDisk
        fd = FolderDisk(path)
        self.folders.append(fd)
        d = Drive(fd.image, "rw")
        d.on_write = lambda: fd.wrote(self.m.cycles / CLOCK_HZ)
        return d

    def insert_folder(self, path):
        """Inserts a Linux folder as a disk while the Mac runs."""
        return self.disk.insert(self._folder_drive(path))

    def sync_folders(self):
        """Writes what the Mac changed on folder disks back to the folders
        now (when the Mac is about to be switched off)."""
        for fd in self.folders:
            if fd.dirty:
                fd.sync()

    def insert_disk(self, path, mode="cow"):
        """Inserts a disk image while the Mac runs (False: no free drive or
        the .Disk driver is not open yet)."""
        return self.disk.insert(Drive(path, mode))

    def op_disk_open(self, r):
        r.d[0] = self.disk.open(r.a[0], r.a[1]) & 0xFFFFFFFF

    def op_disk_prime(self, r):
        r.d[0] = self.disk.prime(r.a[0], r.a[1]) & 0xFFFFFFFF

    def op_disk_control(self, r):
        r.d[0] = self.disk.control(r.a[0], r.a[1]) & 0xFFFFFFFF

    def op_disk_status(self, r):
        r.d[0] = self.disk.status(r.a[0], r.a[1]) & 0xFFFFFFFF

    def _no_drive(self, r):
        code = self.m.r16(r.a[0] + csCode)
        r.d[0] = noErr if code in (1, 65) else nsDrvErr & 0xFFFFFFFF   # killIO, accRun

    def _no_disk(self, r):
        r.d[0] = nsDrvErr & 0xFFFFFFFF

    op_sony_prime = _no_disk
    op_sony_control = op_sony_status = _no_drive

    def op_adbop(self, r):
        """ADBOp(): the ROM talking to the ADB mouse and keyboard
        (Basilisk II's adb.cpp). The reply goes into the buffer at (a0)."""
        m = self.m
        op = r.d[0] & 0xFF
        data = m.r32(r.a[0])
        if op & 0x0F == 0:                              # ADB reset
            self.mouse_reg3 = [0x63, 0x01]
            self.key_reg2 = [0xFF, 0xFF]
            self.key_reg3 = [0x62, 0x05]
            return
        adr, cmd, reg = op >> 4, (op >> 2) & 3, op & 3
        reply = None
        if adr == self.mouse_reg3[0] & 0x0F:
            if cmd == 2 and reg == 3:
                d1, d2 = m.r8(data + 1), m.r8(data + 2)
                if d2 == 0xFE:
                    self.mouse_reg3[0] = (self.mouse_reg3[0] & 0xF0) | (d1 & 0x0F)
                elif d2 in (1, 2, 4):
                    self.mouse_reg3[1] = d2
                elif d2 == 0:
                    self.mouse_reg3[0] = (self.mouse_reg3[0] & 0xD0) | (d1 & 0x2F)
            elif cmd == 3:
                if reg == 1:
                    reply = b"appl" + bytes((300 >> 8, 300 & 0xFF, 1, 3))
                elif reg == 3:
                    reply = bytes(((self.mouse_reg3[0] & 0xF0) | 0x05, self.mouse_reg3[1]))
                else:
                    reply = b""
        elif adr == self.key_reg3[0] & 0x0F:
            if cmd == 2:
                d1, d2 = m.r8(data + 1), m.r8(data + 2)
                if reg == 2:
                    self.key_reg2 = [d1, d2]
                elif reg == 3:
                    if d2 == 0xFE:
                        self.key_reg3[0] = (self.key_reg3[0] & 0xF0) | (d1 & 0x0F)
                    elif d2 == 0:
                        self.key_reg3[0] = (self.key_reg3[0] & 0xD0) | (d1 & 0x2F)
            elif cmd == 3:
                if reg == 2:
                    hi, lo = 0xFF, self.key_reg2[1] | 0xF8
                    for code, bit in ((0x37, 0x01), (0x3A, 0x02), (0x38, 0x04), (0x36, 0x08),
                                      (0x39, 0x20), (0x75, 0x40)):
                        if code in self.keys_down:
                            hi &= ~bit
                    reply = bytes((hi, lo))
                elif reg == 3:
                    reply = bytes(((self.key_reg3[0] & 0xF0) | 0x05, self.key_reg3[1]))
                else:
                    reply = b""
        elif cmd == 3:
            reply = b""
        if reply is not None:
            m.w8(data, len(reply))
            m.wbytes(data + 1, reply)

    # input from Linux: queued here, handed to the Mac at its next interrupt
    def move_mouse(self, h, v):
        self.mouse_pos = self.mouse_at = (h, v)
        self._want_adb()

    def press_mouse(self, down):
        self.mouse_buttons.append(bool(down))
        self._want_adb()

    def press_key(self, code, down):
        self.keys.append(code if down else code | 0x80)
        self._want_adb()

    def _want_adb(self):
        self.pending_adb = True
        self.m.irq(1)

    def adb_interrupt(self):
        """Basilisk II's ADBInterrupt(), absolute mouse."""
        m = self.m
        base = m.r32(0xCF8)
        if not base or base == 0xFFFFFFFF:
            return
        tmp = base + 0x163
        key_base, mouse_base = base + 4, base + 16

        def call(service, a0, d0):
            t = Regs()
            t.a[0], t.a[1], t.a[2], t.a[3] = a0, m.r32(service), m.r32(service + 4), base
            t.d[0] = d0
            if t.a[1]:
                self.execute68k(t.a[1], t)

        if self.mouse_pos is not None:
            h, v = self.mouse_pos
            self.mouse_pos = None
            m.w16(0x82A, h)                 # RawMouse, MTemp
            m.w16(0x828, v)
            m.w16(0x82E, h)
            m.w16(0x82C, v)
            m.w8(0x8CE, m.r8(0x8CF))        # CrsrCouple -> CrsrNew
        while self.mouse_buttons:
            down = self.mouse_buttons.pop(0)
            if down == self.mouse_down:
                continue
            self.mouse_down = down
            b = 0 if down else 0x80
            if self.mouse_reg3[1] == 4:
                m.wbytes(tmp, bytes((3, b, 0x80, 0x88)))
            else:
                m.wbytes(tmp, bytes((2, b, 0x80)))
            call(mouse_base, tmp, (self.mouse_reg3[0] << 4) | 0x0C)
        while self.keys:
            code = self.keys.pop(0)
            if code & 0x80:
                self.keys_down.discard(code & 0x7F)
            else:
                self.keys_down.add(code)
            m.wbytes(tmp, bytes((2, code, 0xFF)))
            call(key_base, tmp, (self.key_reg3[0] << 4) | 0x0C)
        m.w32(tmp, 0)
        m.w32(tmp + 4, 0)

    # Time Manager
    def op_instime(self, r):
        tm, trap = r.a[0], r.d[1]
        m = self.m
        m.w16(tm + qType, (m.r16(tm + qType) & 0x1FFF) | ((trap << 4) & 0x6000))
        self.timers.setdefault(tm, 0)
        r.d[0] = 0

    def op_rmvtime(self, r):
        tm = r.a[0]
        m = self.m
        if tm in self.timers:
            q = m.r16(tm + qType)
            if q & 0x8000:
                m.w16(tm + qType, q & 0x7FFF)
                left = max(0, self.timers[tm] - m.cycles) * 1000000 // CLOCK_HZ
                m.w32(tm + tmCount, (left // 1000) if left > 0x7FFFFFFF else (-left & 0xFFFFFFFF))
            else:
                m.w32(tm + tmCount, 0)
            del self.timers[tm]
        r.d[0] = 0

    def op_primetime(self, r):
        tm, t = r.a[0], s32(r.d[0])
        m = self.m
        if tm not in self.timers:
            r.d[0] = 0
            return

        def cycles(mac):
            us = mac * 1000 if mac > 0 else -mac
            return us * CLOCK_HZ // 1000000

        if m.r16(tm + qType) & 0x4000 and m.r32(tm + tmWakeUp):
            if t == 0:
                t = m.s16(tm + tmCount)
            self.timers[tm] += cycles(t)
        else:
            self.timers[tm] = m.cycles + cycles(t)
        if m.r16(tm + qType) & 0x4000:
            m.w32(tm + tmWakeUp, 0x12345678)
        m.w16(tm + qType, m.r16(tm + qType) | 0x8000)
        r.d[0] = 0

    def timer_interrupt(self):
        m = self.m
        for tm, wake in list(self.timers.items()):
            if tm in self.timers and m.r16(tm + qType) & 0x8000 and wake <= m.cycles:
                m.w16(tm + qType, m.r16(tm + qType) & 0x7FFF)
                addr = m.r32(tm + tmAddr)
                if addr:
                    t = Regs()
                    t.a[0], t.a[1] = addr, tm
                    self.execute68k(addr, t)

    def op_microseconds(self, r):
        us = self.now_us
        r.a[0] = (us >> 32) & 0xFFFFFFFF
        r.d[0] = us & 0xFFFFFFFF

    def op_debugutil(self, r):
        r.d[0] = {0: 3, 1: 0, 2: 0, 3: 0}.get(r.d[0], paramErr & 0xFFFFFFFF)

    def op_scsi_dispatch(self, r):
        """No SCSI bus: every call fails the way an empty bus does."""
        m = self.m
        sp = r.a[7]
        ret = m.r32(sp)
        sel = m.r16(sp + 4)
        sp += 6
        stack = {0: 0, 1: 0, 2: 2, 11: 2, 3: 6, 4: 12, 5: 4, 8: 4, 6: 4, 9: 4,
                 10: 0, 12: 4, 13: 2, 14: 0}.get(sel)
        if stack is None:
            raise BootError("SCSIDispatch(%d): seletor inválido" % sel)
        result = {0: 0, 1: 0, 10: 0, 12: 0, 13: 0, 14: 0}.get(sel, 2)   # scCommErr
        m.w16(sp + stack, result)
        r.a[7] = sp
        r.a[0] = ret
        r.a[1] = sp + stack

    def op_irq(self, r):
        r.d[0] = 0
        if self.pending_60hz:
            self.pending_60hz = False
            m = self.m
            m.w32(0x16A, m.r32(0x16A) + 1)              # Ticks
            if self.started:
                self.timer_interrupt()
                self.ticks_60 += 1
                if self.ticks_60 % 60 == 0:
                    self.disk.interrupt()                 # once a second
                    if self.launch and self.launch_state is None:
                        self._hook_launch()
                    self._check_quit()
                    now = self.m.cycles / CLOCK_HZ
                    for fd in self.folders:
                        fd.maybe_sync(now)
                r.d[0] = 1           # the ROM's handler then runs the VBL tasks
        if self.pending_adb and self.started:
            self.pending_adb = False
            self.adb_interrupt()

    def op_checkload(self, r):
        """A resource was just loaded: switch off System code that would
        replace what the ROM patches already answer (rsrcpatch.py)."""
        m = self.m
        if r.a[0] == 0:
            return
        addr = m.r32(r.a[0]) & 0xFFFFFF
        if addr == 0:
            return
        size = m.r32(addr - 8) & 0xFFFFFF
        rtype, rid = r.d[1], m.s16(r.a[2])
        what = rsrcpatch.check_load(m, rtype, rid, addr, size)
        if what:
            self.log.append((m.cycles, "%s %d: %s" % (struct.pack(">I", rtype).decode("latin-1"), rid, what)))

    def op_fix_bootstack(self, r):
        r.a[1] = RAM_SIZE * 3 // 4

    def op_block_move(self, r):
        pass                    # no code cache to flush

    def op_put_scrap(self, r):
        pass

    # -- looking at it ----------------------------------------------------------------------
    @property
    def screen_base(self):
        return self.m.r32(0x824)                        # ScrnBase

    def screen(self):
        """The screen as rows of bytes, 1 bit per pixel (1 = black)."""
        base, n = self.screen_base, SCREEN_ROWBYTES * SCREEN_H
        if not 0 < base <= RAM_SIZE - n:
            return bytes(n)                 # before the ROM has set ScrnBase
        return self.m.rbytes(base, n)

    def screen_png(self, path, scale=1):
        """Writes the screen as a PNG, without any library beyond zlib."""
        import zlib
        data = self.screen()
        rows = []
        for y in range(SCREEN_H):
            line = data[y * SCREEN_ROWBYTES:(y + 1) * SCREEN_ROWBYTES]
            px = bytearray()
            for b in line:
                for bit in range(7, -1, -1):
                    px.append(0 if b >> bit & 1 else 255)
            if scale > 1:
                px = bytearray(v for v in px for _ in range(scale))
            for _ in range(scale):
                rows.append(b"\0" + bytes(px))
        w, h = SCREEN_W * scale, SCREEN_H * scale

        def chunk(kind, body):
            c = struct.pack(">I", len(body)) + kind + body
            return c + struct.pack(">I", zlib.crc32(kind + body) & 0xFFFFFFFF)

        png = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 0, 0, 0, 0))
        png += chunk(b"IDAT", zlib.compress(b"".join(rows), 6)) + chunk(b"IEND", b"")
        with open(path, "wb") as f:
            f.write(png)
