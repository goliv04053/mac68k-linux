| Programa de teste do protótipo: um aplicativo de Mac mínimo, escrito
| para o mac68k (não é código da Apple). Abre duas janelas, desenha um X
| em cada uma e responde aos eventos como um programa de Mac de 1985:
|
|   - clique numa janela de trás: ela vem para a frente (SelectWindow);
|   - clique na janela da frente: pinta um quadrado de 8x8 no ponto;
|   - caixa de fechar: fecha a janela; fechada a última, o programa sai;
|   - Command-Q: sai.
|
| Montar: sh tests/demo/build.sh   (precisa do binutils-m68k-linux-gnu)
| O resultado, demo.bin, é código 68000 puro, carregado em 0x10000 com
| A5 apontando para as variáveis globais (abaixo de A5).

        .set    EVT,    -400            | EventRecord (16 bytes)
        .set    WHICH,  -404            | WindowPtr de FindWindow
        .set    PT,     -408            | Point
        .set    RECT,   -416            | Rect
        .set    NWIN,   -418            | janelas abertas

        .text
        .globl  _start
_start:
        pea     -4(%a5)                 | InitGraf(@thePort)
        .short  0xA86E
        .short  0xA8FE                  | InitFonts
        .short  0xA912                  | InitWindows
        .short  0xA850                  | InitCursor
        clr.w   NWIN(%a5)
        lea     rect1(%pc),%a0
        lea     title1(%pc),%a1
        bsr     newwin
        lea     rect2(%pc),%a0
        lea     title2(%pc),%a1
        bsr     newwin

loop:   clr.w   -(%sp)                  | GetNextEvent(everyEvent, EVT)
        move.w  #-1,-(%sp)
        pea     EVT(%a5)
        .short  0xA970
        tst.b   (%sp)+
        beq     loop
        move.w  EVT(%a5),%d0
        cmp.w   #1,%d0                  | mouseDown
        beq     mousedown
        cmp.w   #3,%d0                  | keyDown
        beq     keydown
        cmp.w   #6,%d0                  | updateEvt
        beq     update
        bra     loop

mousedown:
        clr.w   -(%sp)                  | FindWindow(where, WHICH)
        move.l  EVT+10(%a5),-(%sp)
        pea     WHICH(%a5)
        .short  0xA92C
        move.w  (%sp)+,%d0
        cmp.w   #3,%d0                  | inContent
        beq     content
        cmp.w   #4,%d0                  | inDrag
        beq     select
        cmp.w   #6,%d0                  | inGoAway
        beq     goaway
        bra     loop

select: move.l  WHICH(%a5),-(%sp)       | SelectWindow
        .short  0xA91F
        bra     loop

content:
        clr.l   -(%sp)                  | FrontWindow
        .short  0xA924
        move.l  (%sp)+,%d0
        cmp.l   WHICH(%a5),%d0
        bne     select
        move.l  WHICH(%a5),-(%sp)       | SetPort
        .short  0xA873
        move.l  EVT+10(%a5),PT(%a5)
        pea     PT(%a5)                 | GlobalToLocal
        .short  0xA871
        move.w  PT(%a5),%d0             | v
        move.w  PT+2(%a5),%d1           | h
        lea     RECT(%a5),%a0
        move.w  %d0,(%a0)
        subq.w  #4,(%a0)
        move.w  %d1,2(%a0)
        subq.w  #4,2(%a0)
        move.w  %d0,4(%a0)
        addq.w  #4,4(%a0)
        move.w  %d1,6(%a0)
        addq.w  #4,6(%a0)
        pea     RECT(%a5)               | PaintRect
        .short  0xA8A2
        bra     loop

goaway: clr.w   -(%sp)                  | TrackGoAway(WHICH, where)
        move.l  WHICH(%a5),-(%sp)
        move.l  EVT+10(%a5),-(%sp)
        .short  0xA91E
        tst.b   (%sp)+
        beq     loop
        move.l  WHICH(%a5),-(%sp)       | DisposeWindow
        .short  0xA914
        subq.w  #1,NWIN(%a5)
        bne     loop
quit:   .short  0xA9F4                  | ExitToShell

keydown:
        move.w  EVT+14(%a5),%d0         | modifiers
        btst    #8,%d0                  | cmdKey
        beq     loop
        move.b  EVT+5(%a5),%d0          | o caractere
        cmp.b   #0x71,%d0               | 'q'
        beq     quit
        cmp.b   #0x51,%d0               | 'Q'
        beq     quit
        bra     loop

update: move.l  EVT+2(%a5),%a2          | a janela
        move.l  %a2,-(%sp)              | BeginUpdate
        .short  0xA922
        move.l  %a2,-(%sp)              | SetPort
        .short  0xA873
        bsr     drawwin
        move.l  %a2,-(%sp)              | EndUpdate
        .short  0xA923
        bra     loop

| Desenha o conteúdo da janela em A2: uma moldura 8 pontos para dentro
| do portRect e um X ligando os cantos dela.
drawwin:
        lea     RECT(%a5),%a0
        move.l  16(%a2),(%a0)           | portRect
        move.l  20(%a2),4(%a0)
        addq.w  #8,(%a0)
        addq.w  #8,2(%a0)
        subq.w  #8,4(%a0)
        subq.w  #8,6(%a0)
        move.w  #2,-(%sp)               | PenSize(2, 2)
        move.w  #2,-(%sp)
        .short  0xA89B
        pea     RECT(%a5)               | FrameRect
        .short  0xA8A1
        move.w  #1,-(%sp)               | PenSize(1, 1)
        move.w  #1,-(%sp)
        .short  0xA89B
        move.w  RECT+2(%a5),-(%sp)      | MoveTo(left, top)
        move.w  RECT(%a5),-(%sp)
        .short  0xA893
        move.w  RECT+6(%a5),-(%sp)      | LineTo(right, bottom)
        move.w  RECT+4(%a5),-(%sp)
        .short  0xA891
        move.w  RECT+6(%a5),-(%sp)      | MoveTo(right, top)
        move.w  RECT(%a5),-(%sp)
        .short  0xA893
        move.w  RECT+2(%a5),-(%sp)      | LineTo(left, bottom)
        move.w  RECT+4(%a5),-(%sp)
        .short  0xA891
        rts

| NewWindow(nil, A0^, A1^, true, documentProc, -1, true, 0)
newwin: clr.l   -(%sp)                  | resultado
        clr.l   -(%sp)                  | wStorage
        move.l  %a0,-(%sp)              | boundsRect
        move.l  %a1,-(%sp)              | title
        move.w  #0x0100,-(%sp)          | visible
        clr.w   -(%sp)                  | procID = documentProc
        move.l  #-1,-(%sp)              | behind = na frente
        move.w  #0x0100,-(%sp)          | goAwayFlag
        clr.l   -(%sp)                  | refCon
        .short  0xA913
        addq.l  #4,%sp
        addq.w  #1,NWIN(%a5)
        rts

rect1:  .short  60, 40, 260, 320        | top, left, bottom, right
rect2:  .short  100, 180, 330, 480
title1: .byte   8
        .ascii  "Primeira"
        .even
title2: .byte   7
        .ascii  "Segunda"
        .even
