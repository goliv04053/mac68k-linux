# Créditos e licenças

- **mac68k-linux**: escrito pelo Claude (Anthropic) em 2026, a pedido de Gabriel, que propôs a ideia de usar a ROM do próprio usuário e janelas separadas no GNOME. Licença GPL versão 3 ou posterior (texto em `COPYING`).
- **Núcleo 68000** (`mac68k/cpu/musashi/`): Musashi, de Karl Stenerud, licença MIT, com o SoftFloat de John R. Hauser (licença própria, livre). Os textos estão em `mac68k/cpu/musashi/`. A ponte em C (`mac68k/cpu/glue.c`) parte da usada no HCX para Linux (`tools/xemu`), do mesmo projeto.
- **Basilisk II** (Christian Bauer e colaboradores, GPL 2 ou posterior): referência para os patches de ROM do Mac Classic e para os drivers. O código que vier dele será marcado no cabeçalho de cada arquivo.
- **Executor** (ARDI e Wolfgang Thaller, MIT): referência de comportamento do Toolbox.
- **Mini vMac** (Paul C. Pratt, GPL 2 somente): só consultado para entender o hardware; nenhum código copiado, porque a licença não é compatível com a GPL 3.
- **Inside Macintosh** (Apple): formato das estruturas do Toolbox (GrafPort, WindowRecord, EventRecord) e números dos traps.

Nenhuma ROM, System, fonte ou programa da Apple faz parte deste repositório. O usuário aponta a ROM de um Mac que ele tem.
