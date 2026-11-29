#!/bin/sh
# Monta tests/demo/demo.s em demo.bin (código 68000 puro).
# Precisa do binutils para m68k (Fedora: binutils-m68k-linux-gnu).
set -e
HERE=$(cd "$(dirname "$0")" && pwd)
AS=${AS:-m68k-linux-gnu-as}
OBJCOPY=${OBJCOPY:-m68k-linux-gnu-objcopy}
T=$(mktemp -d)
$AS -m68000 -o "$T/demo.o" "$HERE/demo.s"
$OBJCOPY -O binary -j .text "$T/demo.o" "$HERE/demo.bin"
rm -rf "$T"
echo "$HERE/demo.bin"
