# mac68k-linux

Programas do Mac clássico (68k) rodando no Linux, cada janela do Mac numa
janela própria do GNOME (GTK4 e libadwaita), em vez de um desktop do Mac
inteiro dentro de uma janela.

O Toolbox (QuickDraw, Window Manager, menus, diálogos, TextEdit) vem da ROM
de um Mac que o próprio usuário tem. O mac68k roda essa ROM num 68000
emulado sem hardware e troca só as bordas: tela, eventos, teclado e mouse,
arquivos, som e área de transferência. Nenhuma ROM ou software da Apple
vem junto.

O estudo de viabilidade e a arquitetura estão no documento
[Camada de compatibilidade Mac 68k para Linux](https://claude.ai/artifact/BGSEDWT545i9jj7YGM93et).

![Duas janelas de um programa 68k no Linux](docs/prototipo.png)

## Estado: protótipo da ponte de janelas

Ainda não roda programas do Mac de verdade. O que já existe:

- **CPU**: o Musashi (68000) com memória de 16 MB no mapa do Mac Classic,
  área de ROM só de leitura, registro de páginas escritas (para só
  redesenhar o que mudou) e os opcodes `EMUL_OP` (0x71xx) que os patches
  de ROM vão usar, como no Basilisk II.
- **Leitor de ROM**: confere a soma de verificação da Apple e diz de que
  Mac é a ROM. Teste a sua com `python3 -m mac68k rom ARQUIVO`.
- **Ponte de janelas** (`mac68k/rootless.py`): cada janela do Mac mora num
  "lote" próprio do espaço de coordenadas e desenha num bitmap só dela,
  mostrado numa janela GTK. Cliques, Ctrl (Command) + teclas, o botão de
  fechar e a troca de foco voltam para o programa como eventos do Mac.
- **Programa de teste** (`tests/demo/demo.s`): um aplicativo de Mac
  mínimo, escrito para este projeto, que abre duas janelas, desenha e
  responde a cliques. Enquanto não há ROM, os poucos traps que ele chama
  são atendidos por um Toolbox de teste em Python (`mac68k/qdtest.py`),
  com a mesma memória que um Mac usa. Com a ROM, esse módulo sai e a
  ponte continua igual.

## Rodar o protótipo

No Fedora:

    sudo dnf install python3-gobject gtk4 libadwaita gcc
    sh mac68k/cpu/build.sh
    python3 -m mac68k demo

Clique numa janela de trás para trazê-la para a frente, clique na da
frente para pintar um quadrado, feche as janelas ou use Ctrl+Q.
`--escala 1` mostra os pixels do Mac no tamanho original.

Testes, sem interface gráfica:

    python3 -m unittest discover -s tests

Para remontar o programa de teste: `sudo dnf install binutils-m68k-linux-gnu`
e `sh tests/demo/build.sh`.

## Próximos passos

1. Boot da ROM do Mac Classic, com os patches do Basilisk II portados para
   Python, até o System 6.0.3 que vem dentro dela.
2. Janelas separadas sobre o Window Manager da ROM, menus na barra de
   título.
3. Arquivos: uma pasta do Linux como volume do Mac, imagens HFS.
4. Teclado completo, área de transferência, cursor e som.
5. App com tela de início, um atalho no menu de aplicativos para cada
   programa do Mac, AppImage.
6. Cor, com uma ROM de Mac II 32 bits.

Créditos e licenças: [CREDITOS.md](CREDITOS.md). Licença: GPL 3 ou posterior.
