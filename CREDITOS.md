# Créditos e licenças

- **mac68k-linux**: escrito pelo Claude (Anthropic) em 2026, a pedido de Gabriel, que propôs a ideia de usar a ROM do próprio usuário e janelas separadas no GNOME. Licença GPL versão 3 ou posterior (texto em `COPYING`).
- **Núcleo 68000** (`mac68k/cpu/musashi/`): Musashi, de Karl Stenerud, licença MIT, com o SoftFloat de John R. Hauser (licença própria, livre). Os textos estão em `mac68k/cpu/musashi/`. A ponte em C (`mac68k/cpu/glue.c`) parte da usada no HCX para Linux (`tools/xemu`), do mesmo projeto.
- **Basilisk II** (Christian Bauer e colaboradores, GPL 2 ou posterior): os patches de ROM do Mac Classic, as respostas aos `EMUL_OP` (relógio e PRAM, Time Manager, ADB, SCSI, instalação dos drivers) e os patches de recursos do System foram portados para Python de `rom_patches.cpp`, `emul_op.cpp`, `timer.cpp`, `adb.cpp`, `rsrc_patches.cpp`, `disk.cpp` e `macos_util.cpp` (`mac68k/classic.py`, `mac68k/rsrcpatch.py`, `mac68k/disks.py`). Os drivers de `mac68k/drivers.py` são os bytes dos arrays de `rom_patches.cpp`, gerados a partir do código dele. Cada arquivo diz no cabeçalho o que veio de lá.
- **machfs** e **macresources** (Elliot Nunn, MIT): montam o volume HFS de uma pasta do Linux e o leem de volta (`mac68k/hfsfolder.py`). São dependências opcionais, instaladas com `pip install machfs`; nenhum código deles foi copiado.
- **Executor** (ARDI e Wolfgang Thaller, MIT): referência de comportamento do Toolbox.
- **Mini vMac** (Paul C. Pratt, GPL 2 somente): só consultado para entender o hardware; nenhum código copiado, porque a licença não é compatível com a GPL 3.
- **Inside Macintosh** (Apple): formato das estruturas do Toolbox (GrafPort, WindowRecord, EventRecord) e números dos traps.

Nenhuma ROM, System, fonte ou programa da Apple faz parte deste repositório. O usuário aponta a ROM de um Mac que ele tem.
