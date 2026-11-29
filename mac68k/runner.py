"""Runs a Mac program in slices, between the Linux side's events.

The CPU runs until the program has nothing to do (it asked for an event
and the queue was empty), until a slice's time is up, or until it quits.
The caller (gtkui.py, or a test) then lets the Linux side draw and
collect input, and calls slice() again: about 60 times a second, which
is also the Mac's own clock (Ticks).
"""

import time

from . import machine as M
from . import qdtest
from . import rootless

LOAD_ADDR = 0x00010000
STACK_TOP = 0x000C0000
A5_WORLD = 0x000D0000
CPU_CYCLES = 200_000


class ProgramError(Exception):
    pass


class Runner:
    def __init__(self, code, ui=None):
        self.m = M.Machine(M.CPU_68000)
        self.bridge = rootless.Bridge(self.m, ui)
        self.toolbox = qdtest.TestToolbox(self.m, self.bridge)
        self.m.wbytes(LOAD_ADDR, code)
        self.m.w32(0x904, A5_WORLD)            # CurrentA5
        self.m.set_a(5, A5_WORLD)
        self.m.sp = STACK_TOP
        self.m.set_reg(M.SR, 0x2000)           # supervisor, interrupts on (a Mac runs that way)
        self.m.pc = LOAD_ADDR
        self.start = time.monotonic()
        self.finished = False
        self.error = None

    def _ticks(self):
        self.m.w32(qdtest.Ticks, int((time.monotonic() - self.start) * 60))

    def slice(self, max_seconds=0.012):
        """Runs the program until it goes idle, quits or uses up the time.
        Returns False once it has quit or crashed."""
        if self.finished:
            return False
        self._ticks()
        tb = self.toolbox
        tb.idle = False
        deadline = time.monotonic() + max_seconds
        try:
            while not tb.idle and time.monotonic() < deadline:
                why, where = self.m.run(CPU_CYCLES)
                if why == "stub":
                    if where == M.ALINE_STUB:
                        tb.trap(self.m.take_aline())
                    else:
                        raise ProgramError(self.m.fault())
                elif why == "emul":
                    raise ProgramError("EMUL_OP %04X sem ROM" % where)
        except qdtest.ExitToShell:
            self.finished = True
        except (ProgramError, qdtest.Unimplemented, M.MachineError) as e:
            self.finished = True
            self.error = str(e)
        self.bridge.flush()
        return not self.finished

    def run_until_idle(self, limit=2.0):
        """For tests: slices until the program waits for an event."""
        end = time.monotonic() + limit
        while time.monotonic() < end:
            alive = self.slice(0.05)
            if not alive or self.toolbox.idle:
                return alive
        raise ProgramError("o programa não ficou ocioso")
