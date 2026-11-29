#!/bin/sh
# Compila o núcleo 68000 (Musashi + glue.c) em mac68k/_cpu.so.
# Uso: sh mac68k/cpu/build.sh [SAÍDA.so]
set -e
HERE=$(cd "$(dirname "$0")" && pwd)
OUT=$(realpath -m "${1:-$HERE/../_cpu.so}")
cd "$HERE"
T=$(mktemp -d)
cc -O2 -o "$T/m68kmake" musashi/m68kmake.c
cp musashi/m68k_in.c "$T/"
(cd "$T" && ./m68kmake . m68k_in.c >/dev/null)
cc -O2 -fPIC -shared -w -I musashi -I "$T" -o "$OUT" glue.c musashi/m68kcpu.c musashi/m68kdasm.c \
   "$T/m68kops.c" musashi/softfloat/softfloat.c -lm
rm -rf "$T"
echo "$OUT"
