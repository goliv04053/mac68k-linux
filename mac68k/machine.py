"""A 68000 Macintosh without hardware.

The CPU is Musashi (MIT license), compiled into _cpu.so from cpu/. This
module gives it a 16 MB address space laid out like a Mac Classic, and
stops the CPU at the points where the Python side takes over:

* a "stub" address: the exception vectors point there, so an A-line trap
  (a Toolbox call) that nobody in the emulated Mac handles, or a crash,
  ends up in Python;
* an EMUL_OP opcode (0x7100-0x71FF): what the ROM patches put where the
  Mac would touch hardware (disk, clock, the 60 Hz interrupt).

Memory map (24-bit, like a Mac Classic):

    000000-3FFFFF  RAM, 4 MB
    400000-47FFFF  the user's ROM (read-only), when there is one
    600000-7FFFFF  window bitmaps: each Mac window draws into one of its
                   own here, outside the application's memory (rootless.py)
"""

import ctypes
import os

MEM_SIZE = 0x01000000
RAM_SIZE = 0x00400000
ROM_BASE = 0x00400000
WINDOW_LO = 0x00600000
WINDOW_HI = 0x00800000

# stubs: one NOP each; reaching any of them stops the CPU
STUB_LO = 0x3000
ALINE_STUB = 0x3000
FAULT_STUB = 0x3004
EXIT_STUB = 0x3008
STUB_HI = 0x3010

CPU_68000 = 1          # Musashi's M68K_CPU_TYPE_68000
CPU_68020 = 3          # M68K_CPU_TYPE_68020

# Musashi register numbers
D0, A0, PC, SR, SP, PPC = 0, 8, 16, 17, 18, 21

_LIB = None


def library():
    global _LIB
    if _LIB is None:
        here = os.path.dirname(os.path.abspath(__file__))
        path = os.environ.get("MAC68K_CPU_LIB") or os.path.join(here, "_cpu.so")
        if not os.path.exists(path):
            raise MachineError("o núcleo 68000 não foi compilado: rode sh mac68k/cpu/build.sh")
        lib = ctypes.CDLL(path)
        lib.mac_mem.restype = ctypes.c_void_p
        lib.mac_run.restype = ctypes.c_int
        lib.mac_run.argtypes = [ctypes.c_int]
        lib.mac_stop_pc.restype = ctypes.c_uint
        lib.mac_stop_op.restype = ctypes.c_uint
        lib.mac_icount.restype = ctypes.c_ulonglong
        lib.mac_cycles.restype = ctypes.c_ulonglong
        lib.mac_set_readonly.argtypes = [ctypes.c_uint, ctypes.c_uint, ctypes.c_int]
        lib.m68k_get_reg.restype = ctypes.c_uint
        lib.m68k_get_reg.argtypes = [ctypes.c_void_p, ctypes.c_int]
        lib.m68k_set_reg.argtypes = [ctypes.c_int, ctypes.c_uint]
        lib.mac_set_stubs.argtypes = [ctypes.c_uint, ctypes.c_uint]
        lib.mac_set_rom.argtypes = [ctypes.c_uint, ctypes.c_uint]
        lib.mac_take_dirty.argtypes = [ctypes.c_uint, ctypes.c_uint, ctypes.c_void_p]
        lib.mac_mark_dirty.argtypes = [ctypes.c_uint, ctypes.c_uint]
        lib.mac_disasm.argtypes = [ctypes.c_uint, ctypes.c_char_p, ctypes.c_int]
        lib.mac_disasm.restype = ctypes.c_uint
        lib.mac_history.argtypes = [ctypes.c_void_p]
        _LIB = lib
    return _LIB


class MachineError(Exception):
    pass


class Machine:
    """The CPU and its memory. Only one exists per process (Musashi keeps
    its state in globals), which matches the plan: one Mac application,
    one machine, one Linux process."""

    def __init__(self, cpu=CPU_68000, stubs=True):
        self.lib = library()
        self.cpu = cpu
        self.lib.mac_init(cpu)
        self.mem = (ctypes.c_ubyte * MEM_SIZE).from_address(self.lib.mac_mem())
        self.mv = memoryview(self.mem).cast("B")
        self.rom = None
        if not stubs:
            # a Mac that boots its own ROM: the ROM sets up the vectors and
            # low memory; nothing of ours lives there
            self.lib.mac_set_stubs(0, 0)
            return
        self.lib.mac_set_stubs(STUB_LO, STUB_HI)
        for a in range(STUB_LO, STUB_HI, 2):
            self.w16(a, 0x4E71)                     # NOP
        for v in range(2, 64):
            self.w32(v * 4, FAULT_STUB)
        self.w32(10 * 4, ALINE_STUB)                # A-line: Toolbox and OS traps

    # -- ROM ----------------------------------------------------------------------------------
    def load_rom(self, rom):
        """Maps a rom.Rom at ROM_BASE, read-only from the CPU's side."""
        data = rom.data
        self.mv[ROM_BASE:ROM_BASE + len(data)] = data
        self.lib.mac_set_rom(ROM_BASE, ROM_BASE + len(data))
        self.rom = rom

    def set_readonly(self, lo, hi, on=True):
        """Makes the 64 KB banks in [lo, hi) read-only for the CPU (writes vanish)."""
        self.lib.mac_set_readonly(lo, hi, 1 if on else 0)

    @property
    def cycles(self):
        """CPU cycles run so far: the machine's clock."""
        return self.lib.mac_cycles()

    def irq(self, level):
        """One interrupt request at `level` (autovectored)."""
        self.lib.mac_irq(level)

    # -- registers ----------------------------------------------------------------------------
    def reg(self, n):
        return self.lib.m68k_get_reg(None, n)

    def set_reg(self, n, v):
        self.lib.m68k_set_reg(n, v & 0xFFFFFFFF)

    def d(self, n):
        return self.reg(D0 + n)

    def a(self, n):
        return self.reg(A0 + n)

    def set_d(self, n, v):
        self.set_reg(D0 + n, v)

    def set_a(self, n, v):
        self.set_reg(A0 + n, v)

    @property
    def sp(self):
        return self.reg(A0 + 7)

    @sp.setter
    def sp(self, v):
        self.set_reg(A0 + 7, v)

    @property
    def sr(self):
        return self.reg(SR)

    @sr.setter
    def sr(self, v):
        self.set_reg(SR, v)

    @property
    def pc(self):
        return self.reg(PC)

    @pc.setter
    def pc(self, v):
        self.set_reg(PC, v)

    # -- memory -------------------------------------------------------------------------------
    def r8(self, a):
        return self.mem[a & 0xFFFFFF]

    def r16(self, a):
        a &= 0xFFFFFF
        return (self.mem[a] << 8) | self.mem[(a + 1) & 0xFFFFFF]

    def r32(self, a):
        return (self.r16(a) << 16) | self.r16(a + 2)

    def s16(self, a):
        v = self.r16(a)
        return v - 0x10000 if v & 0x8000 else v

    def w8(self, a, v):
        self.mem[a & 0xFFFFFF] = v & 0xFF

    def w16(self, a, v):
        a &= 0xFFFFFF
        self.mem[a] = (v >> 8) & 0xFF
        self.mem[(a + 1) & 0xFFFFFF] = v & 0xFF

    def w32(self, a, v):
        self.w16(a, (v >> 16) & 0xFFFF)
        self.w16(a + 2, v & 0xFFFF)

    def rbytes(self, a, n):
        a &= 0xFFFFFF
        return bytes(self.mv[a:a + max(0, n)])

    def wbytes(self, a, data):
        a &= 0xFFFFFF
        self.mv[a:a + len(data)] = data
        self.lib.mac_mark_dirty(a, a + len(data))

    def pstr(self, a):
        return self.rbytes(a + 1, self.r8(a))

    def rect(self, a):
        """(top, left, bottom, right), signed."""
        return tuple(self.s16(a + 2 * i) for i in range(4))

    def wrect(self, a, r):
        for i, v in enumerate(r):
            self.w16(a + 2 * i, v)

    def point(self, a):
        """(v, h), signed."""
        return self.s16(a), self.s16(a + 2)

    def take_dirty(self, lo, hi):
        """The 4 KB pages in [lo, hi) written since the last call."""
        n = (hi - lo) >> 12
        buf = (ctypes.c_ubyte * n)()
        if not self.lib.mac_take_dirty(lo, hi, buf):
            return []
        return [lo + (i << 12) for i in range(n) if buf[i]]

    # -- stack --------------------------------------------------------------------------------
    def push16(self, v):
        self.sp = self.sp - 2
        self.w16(self.sp, v)

    def push32(self, v):
        self.sp = self.sp - 4
        self.w32(self.sp, v)

    def pop16(self):
        v = self.r16(self.sp)
        self.sp = self.sp + 2
        return v

    def pop32(self):
        v = self.r32(self.sp)
        self.sp = self.sp + 4
        return v

    def pops16(self):
        v = self.pop16()
        return v - 0x10000 if v & 0x8000 else v

    def pop_bool(self):
        """A Pascal BOOLEAN argument: a word with the value in its high byte."""
        return bool(self.pop16() >> 8)

    # -- running ------------------------------------------------------------------------------
    def disasm(self, pc):
        buf = ctypes.create_string_buffer(256)
        n = self.lib.mac_disasm(pc, buf, self.cpu)
        return n, buf.value.decode("latin-1")

    def history(self):
        buf = (ctypes.c_uint * 1024)()
        self.lib.mac_history(buf)
        return [a & 0xFFFFFF for a in buf]

    def run(self, cycles):
        """Runs until the CPU stops. Returns ("budget", None), ("stub", address)
        or ("emul", opcode)."""
        why = self.lib.mac_run(cycles)
        if why == 1:
            return "stub", self.lib.mac_stop_pc()
        if why == 2:
            return "emul", self.lib.mac_stop_op()
        return "budget", None

    def take_aline(self):
        """At ALINE_STUB: pops the 68000 exception frame and returns the trap
        word; the PC is left after it, as an RTE would."""
        sp = self.sp
        sr = self.r16(sp)
        pc = self.r32(sp + 2)
        self.sp = sp + (8 if self.cpu != CPU_68000 else 6)
        self.set_reg(SR, sr)
        op = self.r16(pc)
        self.pc = pc + 2
        return op

    def fault(self):
        """At FAULT_STUB: a description of the exception that led there."""
        sp = self.sp
        pc = self.r32(sp + 2)
        return "exceção em %06X (%s)" % (pc, self.disasm(pc)[1])
