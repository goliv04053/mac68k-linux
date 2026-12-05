# Camada de compatibilidade Mac 68k para Linux: estudo de viabilidade

29 de novembro de 2026 · Gabriel de Oliveira Ferreira Machado

> **Atualização (5 de dezembro de 2026).** As duas perguntas em aberto do
> resumo já têm resposta: a pasta HCX tem a ROM do Mac Classic (soma de
> verificação A49F9914, intacta) e o mac68k já a reconhece. O protótipo da
> fase 1 está pronto (veja o [README](../README.md)) e a fase 2, o boot
> dessa ROM, está em andamento. O texto abaixo é o estudo como foi escrito.

## Resumo

**É viável, e o caminho mais curto é o do Classic do Mac OS X: o Mac de
verdade roda por baixo, e só as janelas aparecem no GNOME.** A ROM do
usuário traz o Toolbox inteiro (QuickDraw, Window Manager, menus, diálogos,
TextEdit, Resource Manager). O código novo cuida só das bordas: cada janela
do Mac vira uma janela GTK, e o GTK devolve mouse, teclado, arquivos, som e
área de transferência.

Recomendo começar pela ROM do Mac Classic (512 KB, 68000, preto e branco,
roda do System 6 ao 7.5.5). Ela tem duas vantagens: traz um System 6.0.3
completo dentro da própria ROM, então só o arquivo da ROM já dá boot, e o
Basilisk II já descobriu quais pontos dela precisam de patch. A ROM do Mac
Plus (128 KB) fica como segunda opção, porque pede emular parte do
hardware. A cor fica para uma fase seguinte, com uma ROM de Mac II 32 bits
(IIci), que o Basilisk II também suporta.

O maior truque do projeto é um só: cada janela do Mac recebe sua própria
área de desenho, numa posição do espaço de coordenadas do Mac onde nenhuma
outra janela a cobre. Assim o Window Manager e o QuickDraw da ROM funcionam
sem mudança, e nós só copiamos cada área para a sua janela GTK.

O que faltava decidir (respondido na atualização acima):

- **Qual ROM você tem.** Não achei nenhuma ROM 68k na pasta
  `programasmac`. O CD do System 7.5.3 que está lá não traz ROM (as ROMs
  são chips na placa do Mac). O arquivo "Mac OS ROM" do Mac OS 8.6/9
  existe, mas é dos Macs PowerPC e não serve para uma máquina 68k.
- **Com ou sem o System.** Com o System do usuário (6.0.8 ou 7.x), a
  compatibilidade é a de um Mac de verdade. Com a ROM do Classic, o System
  6.0.3 dela já basta para começar. Um System mais novo (a Apple
  distribuía o 6.0.8 e o 7.5.3 de graça) amplia o que roda.

## O que o HCX já tem

O HCX dá a CPU, as ferramentas e quase todo o lado dos arquivos. Falta tudo
o que é hardware do Mac e tudo o que desenha. O xemu foi feito para rodar
um XCMD de cada vez, sem boot e sem tela.

| Peça do HCX | Onde está | Uso na camada |
| --- | --- | --- |
| CPU 68000/68020 Musashi, com ponte C para Python e paradas em endereços "stub" | `tools/xemu/cpu`, `mac68k.py` | Núcleo da máquina. Precisa de mapa de memória com ROM, E/S e interrupções |
| Moira, segunda CPU para conferir a primeira | `tools/xemu/cpu/hcxmoira.cpp` | Depuração, igual ao HCX |
| File Manager sobre uma pasta do Linux, com Finder info em xattr e forks de recurso em arquivo `.rsrc` | `tools/xemu/filemgr.py`, `hcx/macfiles.py` | Base do volume "Linux" que o Mac enxerga |
| Leitura de imagens HFS, MacBinary, BinHex, StuffIt, Compact Pro, DiskDoubler | `hcx/` | Abrir discos e arquivos baixados direto, sem converter antes |
| Resource Manager, Memory Manager, TextEdit, Scrap, Standard File, Dialog, List e Menu Manager em Python | `tools/xemu/toolbox.py`, `dialogs.py`, `menus.py` | Modo sem ROM, como reserva. Com a ROM, quem faz isso é ela |
| SANE (ponto flutuante do Mac) | `tools/xemu/sane.py` | Só no modo sem ROM; a ROM e o System trazem o deles |
| Fontes do Mac importadas de um disco do usuário | `hcx/macfonts.py` | Pouco uso: com ROM e System, as fontes vêm deles |
| Som MACE e IMA4, fala por speech-dispatcher | `hcx/macsound.py`, `hcx/speech.py` | Saída de som e do MacinTalk mais tarde |
| Ghidra com os traps do Mac e convenção Pascal | `tools/ghidra` | Ler a ROM do usuário para achar onde aplicar os patches |
| Interface GTK4/libadwaita, AppImage, traduções | `hcx/app.py`, `build-appimage.sh`, `tools/i18n.py` | Mesmo padrão de app e de empacotamento |

O que não existe em lugar nenhum do HCX: hardware do Mac (VIA, relógio,
SCC, IWM, SCSI), interrupções, boot da ROM, drivers de disco, saída de
vídeo e entrada de mouse e teclado.

## Como os outros fizeram

O Basilisk II é o modelo mais próximo, e dele dá para aproveitar código.
Ele não emula hardware: aplica patches na ROM do usuário para pular o
hardware e trocar os drivers por chamadas ao emulador. Faz isso também com
a ROM do Mac Classic (512 KB, 68000), em cerca de 30 endereços fixos da ROM
(uma função de 160 linhas), e a licença dele é GPL-2 "ou posterior",
compatível com a GPL-3.

| Projeto | Como roda o Mac | Janelas | Licença | O que aproveitamos |
| --- | --- | --- | --- | --- |
| [Executor](https://github.com/autc04/executor) | Reescreve o Toolbox inteiro em C++, sem ROM e sem System | Um desktop Mac numa janela | MIT | Referência de comportamento do Toolbox e modo sem ROM; dados de traps do Multiversal, que o HCX já usa |
| [Basilisk II](https://github.com/kanjitalk755/macemu) | ROM do usuário com patches, sem hardware; ROMs de Mac Classic e de Mac II 32 bits | Um desktop Mac numa janela | GPL-2 ou posterior | Os patches de ROM do Classic (`rom_patches.cpp`), drivers de disco e o ExtFS (pasta do Linux como volume) |
| [Mini vMac](https://github.com/minivmac/minivmac) | Emula o hardware do Mac Plus, SE, Classic e II, e troca o driver de disquete | Um desktop Mac numa janela | GPL-2 somente | Só leitura, para entender o hardware. Não dá para copiar código para um projeto GPL-3 |
| Clock Signal (fork CLK) | Emula o Mac Plus ciclo a ciclo | Um desktop Mac numa janela | MIT | Referência do hardware do Plus (VIA, IWM, SCC, relógio) |
| Classic do Mac OS X | Mac OS 9 de verdade rodando como um processo | Cada janela do Mac misturada com as do Mac OS X | Fechado | A ideia: é exatamente o que queremos, só que para o GNOME |

Nenhum projeto aberto faz janelas separadas. Esse é o trabalho novo de
verdade.

## Arquitetura proposta

Três camadas: um Mac de verdade sem hardware, uma ponte em Python e as
janelas do GNOME. O Mac não sabe que não tem tela, disco nem teclado,
porque cada ponto em que ele tocaria o hardware foi trocado por uma parada
que a ponte atende.

1. **Máquina.** O Musashi do HCX como 68000, 4 MB de RAM e a ROM do
   usuário no endereço em que o Mac a espera. Não há VIA, SCC, IWM nem
   SCSI. Na carga, a ROM recebe os patches do Basilisk II: pular os testes
   de hardware, trocar os drivers de disco, série e som, o Time Manager e
   a interrupção de 60 Hz por opcodes especiais que param a CPU e chamam a
   ponte. A ROM só é aceita se a soma de verificação bater com uma das
   conhecidas, e o arquivo nunca sai da máquina do usuário.
2. **Boot.** A ROM inicia como num Mac. O System vem do disco embutido da
   ROM do Classic ou de uma imagem de disco do usuário, servida pelo nosso
   driver. No lugar do Finder, o boot abre direto o aplicativo pedido (o
   nome do programa de início fica na memória baixa, em `FinderName`).
   Quando o primeiro `InitWindows` do aplicativo roda, a ponte liga o modo
   de janelas separadas.
3. **Ponte.** Um processo Python com GTK4. Ela roda a CPU em fatias
   curtas, entrega os eventos do GNOME, copia para as janelas GTK o que o
   Mac desenhou e atende os drivers: disco, a pasta do Linux como volume,
   relógio, som e área de transferência.
4. **Bordas no GNOME.** Uma janela GTK por janela do Mac, menus do
   aplicativo na barra de título, área de transferência do GTK, arquivos
   numa pasta do Linux e som pelo PipeWire.

Cada aplicativo do Mac roda na sua própria máquina, num processo próprio.
Se um travar, os outros continuam, e o GNOME o mostra como um programa
separado.

```
 GNOME           janela GTK   janela GTK   menus   área de transf.   pasta do Linux   som
                     ▲            ▲          ▲            ▲                ▲            ▲
 Ponte (Python)   lotes e bitmaps · eventos · drivers (disco, ExtFS, relógio, som, scrap)
                     ▲                                    ▲
 Máquina          Musashi 68000 · 4 MB de RAM · ROM do usuário com patches (EMUL_OP 0x71xx)
```

A única peça sem equivalente em outro projeto é a de lotes e bitmaps, que
separa as janelas; o resto tem referência no Basilisk II ou no HCX.

## Janelas separadas: Window Manager e QuickDraw

**A ideia: cada janela do Mac mora num "lote" próprio do espaço de
coordenadas e desenha num bitmap só dela.** As coordenadas globais do Mac
vão de −32768 a 32767, e a tela do Classic usa só 512 × 342 disso. A ponte
coloca cada janela num lote onde nenhuma outra a cobre. Assim o Window
Manager da ROM calcula regiões visíveis inteiras, manda os eventos de
atualização certos e o `FindWindow` acerta sozinho, sem que a gente
reescreva nada dele.

O que a ponte intercepta, sempre deixando a ROM fazer o trabalho e agindo
antes ou depois dela:

1. **Criação** (`NewWindow`, `GetNewWindow`, `NewCWindow` e, por tabela,
   `NewDialog` e os alertas). Antes da ROM, a ponte desloca o retângulo
   pedido para um lote livre e guarda a posição original como sugestão
   para o GNOME. Depois, troca o `portBits` da janela por um bitmap
   próprio, fora da RAM do aplicativo, com `bounds` ajustado para que as
   coordenadas locais continuem as mesmas. Daí em diante o QuickDraw da
   ROM desenha nesse bitmap sem saber de nada.
2. **Moldura.** Para as molduras padrão (documento, diálogo, alerta, com ou
   sem zoom e caixa de redimensionar), a janela GTK usa a barra de título
   do libadwaita: título do `SetWTitle`, botão de fechar como a caixa de
   fechar, maximizar como o zoom. Para um WDEF próprio (paletas redondas,
   janelas de jogo), a janela GTK fica sem decoração e o WDEF é chamado
   com o `WMgrPort` apontado para o bitmap da janela, então ele mesmo
   desenha a moldura. O mesmo caminho dá uma opção "moldura do Mac" para
   quem quiser o visual original.
3. **Ordem e foco.** Quando o aplicativo chama `SelectWindow`,
   `BringToFront`, `ShowWindow`, `HideWindow` ou `DisposeWindow`, a ponte
   faz o mesmo com a janela GTK. No sentido contrário, quando o usuário
   clica numa janela GTK que não é a da frente, a ponte entrega ao
   aplicativo um clique na barra de título dela. O próprio aplicativo
   chama `SelectWindow`, como num Mac, e nenhuma regra de ordem é
   reescrita.
4. **Tamanho e posição.** Redimensionar a janela GTK vira um `inGrow`
   seguido de `SizeWindow`, e a ponte troca o bitmap pelo do tamanho novo.
   Um `MoveWindow` do aplicativo não tira a janela do lote: vira só uma
   sugestão de posição para o GNOME.
5. **Cópia para a tela.** A CPU marca em C as páginas de memória escritas.
   A cada volta do laço de eventos do aplicativo e a 60 Hz, a ponte
   converte só os bitmaps que mudaram (1 bit por pixel, ou 8 bits na fase
   de cor) para uma textura GTK. No Classic, uma janela de tela inteira
   tem 22 KB, então o custo é pequeno.

O cursor também vem do Mac: `SetCursor` e `InitCursor` viram um
`GdkCursor` feito do `CURS` do aplicativo, mostrado só sobre as janelas
dele.

## Menus, eventos, arquivos e o resto

As outras bordas seguem a mesma regra: o Mac continua fazendo o trabalho
dele, e a ponte só troca a ponta que toca o mundo de fora.

| Borda | No Mac | No GNOME | Como liga |
| --- | --- | --- | --- |
| Menus | Barra de menus, `MenuSelect`, `MenuKey` | Barra de menus GTK em cada janela do aplicativo | `InsertMenu`, `DrawMenuBar`, `EnableItem`, `CheckItem` e `SetItem` atualizam um `GMenu`. A barra do Mac existe mas ninguém a vê. Escolher um item devolve o número do menu e do item a `MenuSelect`, como se o mouse tivesse sido solto ali. O menu da maçã vira o menu do aplicativo |
| Mouse | Fila de eventos, `Mouse` e `MBState` na memória baixa | Cliques e movimento nas janelas GTK | Coordenada da janela GTK mais a origem do lote dá a coordenada global do Mac; `PostEvent` com `mouseDown` e `mouseUp` |
| Teclado | `keyDown`, `autoKey`, `KeyMap` | Teclas do GDK | A tabela de códigos de tecla do Clock Signal; o caractere vem do GDK convertido para MacRoman, então acentos e o teclado ABNT2 funcionam. Ctrl vira Command, Alt vira Option |
| Arquivos | File Manager e drivers de disco | Uma pasta do Linux e imagens de disco | Imagens HFS pelo driver de disco do Basilisk II. A pasta do Linux como volume pelo ExtFS, com o Finder info em xattr e o fork de recurso em `.rsrc`, igual ao HCX. `.sit`, `.cpt` e `.hqx` abertos pelo código do HCX |
| Área de transferência | Scrap Manager (`TEXT`, `PICT`) | Área de transferência do GTK | Patch em `PutScrap` e leitura ao ativar o aplicativo, como o Basilisk II faz; `PICT` convertido pelo decodificador do HCX |
| Som | Buffer de som e Sound Manager | PipeWire ou PulseAudio | O Basilisk II não tem som com a ROM do Classic. Ler o buffer de som a cada interrupção de 60 Hz, como o hardware faz, é trabalho novo |
| Tempo | Interrupção de 60 Hz, `Ticks`, Time Manager, relógio | Relógio do Linux | Interrupção nível 1 disparada pela ponte; Time Manager e data e hora em Python, como no Basilisk II |
| Abrir documentos | `AppParmHandle` (System 6), evento `odoc` (System 7) | Abrir com, arrastar para a janela | O arquivo de inicialização do `.desktop` passa os documentos ao boot |
| Impressão | Printing Manager | Diálogo de impressão do GTK | Fica para o fim: um driver que gera PDF |

## Riscos e limites

O risco que pode mudar o desenho é o Wayland: o GNOME não deixa um
programa escolher onde suas janelas aparecem. Os outros têm saída
conhecida.

| Risco | Por que importa | Saída |
| --- | --- | --- |
| Wayland não posiciona janelas | Paletas e janelas de ferramentas ficam onde o GNOME quiser, não ao lado do documento | Paletas como janelas filhas (`transient_for`) do documento; modo X11 (XWayland) opcional para quem quer posições exatas |
| Programas que desenham direto na tela | Jogos e alguns utilitários escrevem em `ScrnBase` ou `screenBits`, fora de qualquer janela | Modo "tela inteira" por aplicativo: uma janela GTK com o desktop do Mac inteiro, como o Mini vMac. A ponte detecta escrita na memória da tela e sugere esse modo |
| Região do desktop | O Window Manager pode recortar janelas pela `GrayRgn` (o desktop), e os lotes ficam fora da tela | Fazer a `GrayRgn` cobrir todos os lotes. Precisa ser conferido na ROM real com o Ghidra |
| ROM e System são da Apple | Não podem ir no repositório nem no AppImage | O usuário aponta o arquivo; aceitamos só somas de verificação conhecidas; nada é copiado para fora da máquina dele |
| Patches dependem da versão da ROM | Os do Basilisk II são endereços fixos de uma ROM do Classic | Uma tabela de patches por soma de verificação; o Ghidra do HCX ajuda a achar os pontos numa ROM nova |
| Licenças | Mini vMac é GPL-2 somente | Copiar só do Basilisk II (GPL-2 ou posterior), do Executor e do Clock Signal (MIT); o Mini vMac só como leitura |
| Classic é preto e branco e 68000 | Muito programa de 1989 em diante pede cor ou 68020 | Fase de cor com ROM de Mac II 32 bits e CPU 68030 com FPU; o Musashi tem os dois |
| Memória de 4 MB | Limite do Classic | Basta para System 6 e 7 com um aplicativo por máquina; os bitmaps das janelas ficam fora dessa RAM |
| Aplicativos que dependem da sobreposição | Alguns calculam o que fica atrás de outra janela | Raros; no pior caso, o modo tela inteira |
| Desempenho | A CPU é C, mas a ponte é Python | O Musashi em C é muito mais rápido que um 68000 de 8 MHz (a medir no protótipo); só as paradas vão ao Python, e o caminho quente (páginas sujas, conversão de bitmap) fica em C |

## Plano em fases

O protótipo começa pela parte que não depende da ROM: a ponte de janelas.
As fases seguintes só andam com uma ROM em mãos.

1. **Protótipo da ponte, sem ROM.** Repositório `mac68k-linux` com a CPU
   copiada do HCX, um mapa de memória com lugar para a ROM e o carregador
   de ROM que confere a soma de verificação e diz qual Mac ela é. Um
   programa 68k de teste, escrito por nós, cria duas janelas e desenha
   nelas com traps atendidos por um QuickDraw mínimo em Python, que só
   existe para o teste. A ponte mostra cada janela do Mac numa janela GTK
   própria, nos lotes, e devolve os cliques: o programa desenha onde você
   clicou, e fechar a janela GTK fecha a do Mac. Quando a ROM chegar, o
   QuickDraw de teste sai e a ponte fica. *(Pronto.)*
2. **Boot da ROM do Classic.** Os patches do Basilisk II portados para o
   Python, a interrupção de 60 Hz e o driver de disco. Meta: o System
   6.0.3 da ROM dá boot até o Finder, primeiro em modo tela inteira.
   *(Em andamento.)*
3. **Janelas separadas com a ROM.** Lotes e `portBits` sobre o Window
   Manager real, molduras do libadwaita, foco, menus GTK. Meta: um
   aplicativo simples, como o MacPaint ou o MacWrite do usuário, abrindo
   direto, sem Finder, em janelas do GNOME.
4. **Arquivos.** Pasta do Linux como volume, imagens HFS e os formatos que
   o HCX já abre. Meta: abrir e salvar documentos em `~/Documentos`.
5. **Teclado, área de transferência, cursor e som.**
6. **App e empacotamento.** Tela de início para escolher a ROM e os
   programas, "Adicionar ao menu de aplicativos" (um `.desktop` por
   programa do Mac), AppImage e traduções.
7. **Cor.** ROM de Mac II 32 bits, 68030 com FPU, Color QuickDraw com um
   `PixMap` por janela.

A ROM fica só no computador do usuário e na máquina de testes, nunca no
repositório.
