/* The glue between Musashi and the Python side of mac68k: a flat 16 MB
 * memory (24-bit addresses, like a 68000 Mac), a read-only ROM area,
 * a record of which 4 KB pages were written (so the bridge only redraws
 * the windows whose bitmaps changed), and three ways to stop the CPU and
 * hand over to Python:
 *
 *   - reaching a "stub" address (the exception vectors point there);
 *   - an EMUL_OP opcode, 0x7100-0x71FF (MOVEQ with bit 8 set, illegal on
 *     every 680x0), which is what the ROM patches put where the Mac would
 *     touch hardware; the same trick as Basilisk II;
 *   - running out of the instruction budget.
 *
 * Based on the glue of HCX's tools/xemu (GPL-3.0 or later). Musashi is
 * MIT licensed (musashi/readme.txt).
 */
#include <stdlib.h>
#include <string.h>
#include "musashi/m68k.h"

#define MEM_SIZE 0x01000000u
#define ADDR(a) ((a) & (MEM_SIZE - 1))
#define PAGE_SHIFT 12
#define NPAGES (MEM_SIZE >> PAGE_SHIFT)

static unsigned char *mem;
static unsigned char dirty[NPAGES];
static unsigned int stub_lo, stub_hi;
static unsigned char readonly[256];       /* per 64 KB bank: writes there are ignored */
static unsigned int stop_pc, stop_op;
static int stopped;                       /* 0 budget, 1 stub, 2 EMUL_OP */
static unsigned long long icount, total_cycles;
static unsigned int history[1024];

unsigned char *mac_mem(void) { return mem; }

int mac_init(int cpu_type)
{
    if (!mem) {
        mem = calloc(MEM_SIZE, 1);
        if (!mem) return -1;
        m68k_init();
    }
    memset(mem, 0, MEM_SIZE);
    memset(dirty, 0, sizeof dirty);
    memset(readonly, 0, sizeof readonly);
    /* a new machine starts at time zero with no interrupt pending, even
     * when an earlier one ran in this process */
    total_cycles = icount = 0;
    stopped = 0;
    m68k_set_cpu_type(cpu_type);
    m68k_set_irq(0);
    return 0;
}

void mac_set_stubs(unsigned int lo, unsigned int hi) { stub_lo = lo; stub_hi = hi; }
/* Makes [lo, hi) (64 KB banks) read-only, or writable again. The ROM is
 * read-only; so is every bank where a real Mac has nothing or hardware:
 * memory there stays zero, so reads give 0 and writes vanish, which is
 * what Basilisk II's dummy bank does. */
void mac_set_readonly(unsigned int lo, unsigned int hi, int on)
{
    for (unsigned int b = ADDR(lo) >> 16; b < 256 && (b << 16) < hi; b++)
        readonly[b] = on;
}
void mac_set_rom(unsigned int lo, unsigned int hi) { mac_set_readonly(lo, hi, 1); }

void mac_instr_hook(unsigned int pc)
{
    history[icount & 1023] = pc;
    icount++;
    pc = ADDR(pc);
    if (pc >= stub_lo && pc < stub_hi) {
        stop_pc = pc;
        stopped = 1;
        m68k_end_timeslice();
    }
}

int mac_illg(int opcode)
{
    if ((opcode & 0xFF00) == 0x7100) {
        stop_op = opcode;
        stop_pc = ADDR(m68k_get_reg(NULL, M68K_REG_PPC));
        stopped = 2;
        m68k_end_timeslice();
        return 1;               /* handled: execution goes on after it */
    }
    return 0;                   /* a real illegal instruction */
}

/* Runs about `cycles` cycles. Returns 0 (budget used up), 1 (a stub was
 * reached: mac_stop_pc) or 2 (an EMUL_OP: mac_stop_op). */
int mac_run(int cycles)
{
    stopped = 0;
    total_cycles += m68k_execute(cycles);
    return stopped;
}

unsigned int mac_stop_pc(void) { return stop_pc; }
unsigned int mac_stop_op(void) { return stop_op; }
unsigned long long mac_icount(void) { return icount; }
unsigned long long mac_cycles(void) { return total_cycles; }

/* An interrupt request at `level`; it is dropped when the CPU takes it
 * (autovector), so each call is one interrupt, like Basilisk II's. */
void mac_irq(int level) { m68k_set_irq(level); }
int mac_int_ack(int level)
{
    (void)level;
    m68k_set_irq(0);
    return M68K_INT_ACK_AUTOVECTOR;
}

void mac_history(unsigned int *out)
{
    for (int i = 0; i < 1024; i++)
        out[i] = history[(icount + i) & 1023];
}

/* Which 4 KB pages in [lo, hi) were written since the last call: one byte
 * per page into out, then the marks are cleared. Returns how many were. */
int mac_take_dirty(unsigned int lo, unsigned int hi, unsigned char *out)
{
    int n = 0;
    for (unsigned int p = lo >> PAGE_SHIFT, i = 0; p < (hi >> PAGE_SHIFT) && p < NPAGES; p++, i++) {
        out[i] = dirty[p];
        n += dirty[p];
        dirty[p] = 0;
    }
    return n;
}

/* Marks a range as written (Python writes into memory directly). */
void mac_mark_dirty(unsigned int lo, unsigned int hi)
{
    for (unsigned int p = ADDR(lo) >> PAGE_SHIFT; p <= (ADDR(hi - 1) >> PAGE_SHIFT) && p < NPAGES; p++)
        dirty[p] = 1;
}

/* Memory access for Musashi (big-endian). */
unsigned int m68k_read_memory_8(unsigned int a) { return mem[ADDR(a)]; }
unsigned int m68k_read_memory_16(unsigned int a)
{
    a = ADDR(a);
    return (mem[a] << 8) | mem[ADDR(a + 1)];
}
unsigned int m68k_read_memory_32(unsigned int a)
{
    return (m68k_read_memory_16(a) << 16) | m68k_read_memory_16(a + 2);
}
static inline void wr8(unsigned int a, unsigned int v)
{
    a = ADDR(a);
    if (readonly[a >> 16]) return;
    mem[a] = v;
    dirty[a >> PAGE_SHIFT] = 1;
}
void m68k_write_memory_8(unsigned int a, unsigned int v) { wr8(a, v); }
void m68k_write_memory_16(unsigned int a, unsigned int v)
{
    wr8(a, v >> 8);
    wr8(a + 1, v);
}
void m68k_write_memory_32(unsigned int a, unsigned int v)
{
    m68k_write_memory_16(a, v >> 16);
    m68k_write_memory_16(a + 2, v & 0xFFFF);
}
unsigned int m68k_read_disassembler_8(unsigned int a) { return m68k_read_memory_8(a); }
unsigned int m68k_read_disassembler_16(unsigned int a) { return m68k_read_memory_16(a); }
unsigned int m68k_read_disassembler_32(unsigned int a) { return m68k_read_memory_32(a); }

unsigned int mac_disasm(unsigned int pc, char *buf, int cpu_type)
{
    return m68k_disassemble(buf, pc, cpu_type);
}
