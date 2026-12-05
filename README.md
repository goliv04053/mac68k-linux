# mac68k-linux

Programas do Mac clássico (68k) rodando no Linux, cada janela do Mac numa
janela própria do GNOME (GTK4 e libadwaita), em vez de um desktop do Mac
inteiro dentro de uma janela.

O Toolbox (QuickDraw, Window Manager, menus, diálogos, TextEdit) vem da ROM
de um Mac que o próprio usuário tem. O mac68k roda essa ROM num 68000
emulado sem hardware e troca só as bordas: tela, eventos, teclado e mouse,
arquivos, som e área de transferência. Nenhuma ROM ou software da Apple
vem junto.

O estudo de viabilidade e a arquitetura estão em
[docs/estudo-de-viabilidade.md](docs/estudo-de-viabilidade.md).

![Duas janelas de um programa 68k de teste no Linux](docs/prototipo.png)

## Estado: a ROM do Mac Classic dá boot

Com a ROM do Mac Classic, o mac68k já liga um Mac de verdade: o System
6.0.3 que vem dentro da própria ROM chega ao Finder em poucos segundos,
com o desktop inteiro numa janela do GNOME. Mouse e teclado funcionam
(Ctrl é a tecla Command, Alt é a Option). Imagens de disco (disquetes e
HDs) entram como drives, e um programa pode abrir direto, sem o Finder:
com o disco de sistema do System 6.0.7, o HyperCard 1.2.5 abre sozinho na
janela, com os menus dele na barra de menus do GNOME, e a janela fecha
quando ele fecha. As janelas separadas, uma por janela do Mac, são o passo
seguinte.

O que já existe:

- **CPU**: o Musashi (68000) com memória de 16 MB no mapa do Mac Classic:
  4 MB de RAM, a ROM só de leitura em 0x400000 e o resto vazio (onde o
  Mac tem os chips de E/S). Os opcodes `EMUL_OP` (0x71xx) param a CPU
  onde o Mac tocaria o hardware, como no Basilisk II.
- **Boot da ROM** (`mac68k/classic.py`): os patches do Basilisk II para a
  ROM do Classic, portados para Python, e as respostas a cada parada:
  relógio e PRAM, Time Manager, interrupção de 60 Hz, ADB (mouse e
  teclado), driver de série vazio, e os patches nos recursos
  do System que trocariam essas partes (`mac68k/rsrcpatch.py`). O tempo do
  Mac é o relógio da CPU emulada, então um boot é sempre igual.
- **Discos** (`mac68k/disks.py`): o driver `.Disk` do Basilisk II,
  portado. Cada imagem (HFS cru, DiskCopy 4.2, com cabeçalho de até
  511 bytes, ou com mapa de partições da Apple, como as de HDs e CDs) vira
  um drive. Por padrão o Mac pode escrever, mas as mudanças
  ficam só na memória e o arquivo não muda. Um disco de sistema dá boot no
  lugar do System da ROM; os outros são montados depois do boot, como um
  disquete inserido.
- **System 7**: o CD do System 7.5.3 dá boot com a ROM do Classic e chega
  ao Finder, com o File System Manager 1.2 (o que o extfs do Basilisk II
  precisa para mostrar uma pasta ao vivo). Para isso o mac68k desliga, como
  faz no System 6, o gerenciador de ADB e o despachante de interrupções da
  VIA que o System 7 traz. Programas no System 7 ainda não foram testados.
- **Pasta do Linux como disco** (`mac68k/hfsfolder.py`): uma pasta vira
  um disco HFS de verdade para o System 6, montado com o
  [machfs](https://github.com/elliotnunn/machfs). Dois segundos depois de o
  Mac parar de gravar, o que ele criou, mudou ou apagou volta para a pasta
  (o que ele apaga vai para a Lixeira do GNOME). Textos ficam em UTF-8 do
  lado do Linux; tipo e criador de outros arquivos ficam em `nome.idump` e o
  resource fork em `nome.rdump`, como nas ferramentas do machfs. O que muda
  do lado do Linux aparece quando a pasta é inserida de novo. O System 6 não
  tem um jeito documentado de ligar uma pasta ao vivo; isso fica para os
  Macs com System 7, com o extfs do Basilisk II.
- **Abrir um programa sem o Finder** (`--abrir`): quando o Finder sobe, o
  mac68k desvia o `SystemTask` por um trecho de código seu; assim que o
  disco do programa está montado, a pasta dele vira a pasta padrão (como o
  Finder faz) e o `_Launch` abre o programa. Antes o mac68k confere no
  File Manager que o programa existe, porque um `_Launch` que falha trava o
  Mac num alerta. Quando o programa fecha, a janela fecha junto.
- **Menus no GNOME** (`mac68k/toolbox.py`): os menus do programa são lidos
  da `MenuList` do Mac e viram uma barra de menus do GTK, com itens
  desligados, marcas e atalhos (Ctrl no lugar de Command); a barra do Mac
  sai de vista. Escolher um item clica no título do menu no Mac, e o
  `MenuSelect`, desviado, responde o item na hora, sem abrir o menu. Um menu
  que o GNOME não sabe mostrar (a paleta Tools do HyperCard) leva ao
  Desktop do Mac, que continua no menu da janela.
- **Atalhos no GNOME** (`mac68k/shortcut.py`): um programa do Mac entra
  no menu de aplicativos como um programa do Linux, com o ícone dele (o
  `ICN#` achado pelo `BNDL`/`FREF`, lido enquanto ele roda) e um id de
  aplicativo próprio, para o GNOME agrupar as janelas dele.
- **Leitor de ROM**: confere a soma de verificação da Apple e diz de que
  Mac é a ROM. Teste a sua com `python3 -m mac68k rom ARQUIVO`.
- **Ponte de janelas** (`mac68k/rootless.py`): cada janela do Mac mora num
  "lote" próprio do espaço de coordenadas e desenha num bitmap só dela,
  mostrado numa janela GTK. Por enquanto funciona com o programa de teste
  (`tests/demo/demo.s`) e um Toolbox de teste em Python
  (`mac68k/qdtest.py`); o próximo passo é ligá-la ao Window Manager da ROM.

## Rodar

No Fedora:

    sudo dnf install python3-gobject gtk4 libadwaita gcc
    sh mac68k/cpu/build.sh
    pip install --user machfs        # só para usar pastas do Linux como disco

Depois, abra o mac68k:

    python3 -m mac68k

Na primeira vez ele pede a ROM de um Mac que você tem: arraste o arquivo
para a janela ou escolha pelo botão (vale também um ZIP com várias ROMs;
ele pega a que sabe ligar, por enquanto a do Mac Classic). O mac68k confere
a soma de verificação, guarda uma cópia em `~/.local/share/mac68k/roms/` e
passa a usá-la sempre: das próximas vezes o Mac liga direto. A cópia fica
só no seu computador. No menu da janela dá para trocar ou esquecer a ROM, e
o item "Desktop do Mac" mostra o desktop inteiro do Mac (hoje a única
vista; quando as janelas separadas chegarem, ele continua como opção).

Pela linha de comando:

    python3 -m mac68k boot classic.rom        # esta ROM, só desta vez
    python3 -m mac68k boot --png tela.png     # sem janela: 15 s de Mac e salva a tela
    python3 -m mac68k boot --disco sistema.img --disco hypercard.img
    python3 -m mac68k boot --disco sistema.img --disco hypercard.img \
        --abrir "HyperCard & Stacks:HyperCard"    # só o HyperCard, sem o Finder
    python3 -m mac68k boot --disco sistema.img --pasta ~/Documentos/Mac

Para pôr o programa no menu de aplicativos do GNOME, use "Criar atalho no
GNOME" no menu da janela enquanto ele está aberto, ou:

    python3 -m mac68k atalho --disco sistema.img --disco hypercard.img \
        --abrir "HyperCard & Stacks:HyperCard"
    python3 -m mac68k atalho --abrir "HyperCard & Stacks:HyperCard" --remover

Com o Mac ligado, dá também para arrastar uma imagem de disco ou uma pasta
para a janela (ou usar "Inserir pasta como disco…" no menu): o disco
aparece no Finder em um segundo. Ao fechar a janela, o que faltava gravar
vai para a pasta. Imagens de disco da Apple
(System, HyperCard) ficam por sua conta, como a ROM.

`--escala 1` mostra os pixels do Mac no tamanho original.

O protótipo das janelas separadas, com o programa de teste:

    python3 -m mac68k demo

Testes, sem interface gráfica (os de boot só rodam com a ROM; os de disco
e de pasta precisam de `pip install machfs`):

    MAC68K_ROM=classic.rom python3 -m unittest discover -s tests

Para remontar o programa de teste: `sudo dnf install binutils-m68k-linux-gnu`
e `sh tests/demo/build.sh`.

## Próximos passos

1. O Finder no GNOME: abrir documentos do Mac com dois cliques no
   Nautilus, tipo e criador como tipos MIME com ícone, Lixeira e ejetar,
   "Get Info" nas Propriedades do Nautilus, atalhos para os acessórios.
2. Janelas separadas sobre o Window Manager da ROM, cada uma com a
   barra de título do libadwaita. Uma extensão opcional do GNOME Shell
   para posicionar paletas ao lado do documento.
3. Teclado completo, área de transferência, cursor e som.
4. AppImage.
5. Cor e System 7, com uma ROM de Mac II 32 bits; a pasta do Linux ao vivo
   pelo extfs do Basilisk II.

Créditos e licenças: [CREDITOS.md](CREDITOS.md). Licença: GPL 3 ou posterior.
