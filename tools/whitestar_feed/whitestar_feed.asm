; PAD's score feed for Stern Whitestar (PAD-2756): runs in front of the game's own timer interrupt (FIRQ, 976 a second),
; watches the player number and the scores, and sends lines of JSON out of the I/O board's J3 pin 11 as serial:
; 57600 baud, 8N1, 5 V, idle high, one character per interrupt (350 of its 2048 cycles, and only while a line goes out).
;
; build.py assembles it and writes feed.json; the app needs no assembler. Set from outside, per game:
;   ORG      where it goes          SCORES  player 1's score: 5 bytes of BCD, the other players' behind it
;   RAM      42 bytes of its own    CUR     the player up (0: no game), the ball, the number of players
;   SHADOW   the game's own copy of what it last wrote to $200b
; The caller (a few bytes the app makes) has saved D, X, Y and U; interrupts are off all through it.
PORT    equ     $200b
BIT     equ     $20             ; J3 pin 11: most Stern games leave it high (Monopoly and the Sega ones use it)
; what it keeps there, from U on
TX      equ     0       ; the next character of the line; 0: nothing to send
RET     equ     2       ; where the line goes on after a shared piece
TMR     equ     4       ; until the next score line may go
FLD     equ     6       ; the number being written, 0: none
PL      equ     7
DIG     equ     8
NZ      equ     9       ; past the leading zeros
ON      equ     10      ; a game is on
DEB     equ     11
BALL    equ     12
IDX     equ     13
GAMES   equ     16      ; BCD
N       equ     14
UP      equ     15
SC      equ     RAM+18      ; the scores as last sent, 20 bytes
; with INITIALS 1 (whitestar_initials.asm asks the players for theirs, in a piece of its own):
HOLD    equ     38      ; that piece is sending: start no line here
SAID    equ     39      ; it has sent the final line
ASKED   equ     40
CLOCK   equ     41      ; one more every interrupt, for that piece

        org     ORG
body    ldu     #RAM
        ifne    INITIALS
        inc     CLOCK,u
        endc
        ldx     TX,u
        lbne    sending
        ifne    INITIALS
        tst     HOLD,u
        bne     out
        endc
        ldx     TMR,u
        beq     a1
        leax    -1,x
        stx     TMR,u
a1      clrb                    ; B: is a game on
        lda     >CUR
        beq     a2
        lda     >CUR+2
        beq     a2
        incb
a2      cmpb    ON,u
        beq     steady
        inc     DEB,u            ; for a quarter of a second, so a game that is being set up is not half read
        lda     DEB,u
        cmpa    #250
        blo     out
        tst     ON,u
        beq     start
        clr     ON,u
        bsr     snap
        ldx     #s_over
        ifne    INITIALS
        tst     SAID,u
        beq     begin
        ldx     #s_end
        endc
        bra     begin
start   lda     #1
        sta     ON,u
        ifne    INITIALS
        clr     SAID,u
        clr     ASKED,u
        endc
        lda     >CUR+1
        sta     BALL,u
        lda     GAMES+1,u
        adda    #1
        daa
        sta     GAMES+1,u
        lda     GAMES,u
        adca    #0
        daa
        sta     GAMES,u
        bsr     snap
        ldx     #s_start
begin   stx     TX,u
        clra
        clrb
        sta     FLD,u
        sta     DEB,u
        std     RET,u
        ldd     #1950           ; 2 seconds
        std     TMR,u
out     rts

steady  clr     DEB,u
        tstb
        beq     out
        lda     >CUR+1
        cmpa    BALL,u
        blo     start           ; back to ball 1: begun again with the start button
        sta     BALL,u
        ldx     TMR,u
        bne     out
        lda     >CUR+2
        cmpa    #4
        bhi     a3
        cmpa    N,u
        bne     moved
a3      ldb     IDX,u            ; one byte of the scores each time
        incb
        cmpb    #20
        blo     a4
        clrb
a4      stb     IDX,u
        ldx     #SCORES
        lda     b,x
        ldx     #SC
        cmpa    b,x
        beq     out
moved   bsr     snap
        ldx     #s_score
        bra     begin

snap    lda     >CUR
        beq     b1
        sta     UP,u
b1      lda     >CUR+2
        beq     b3
        cmpa    #4
        bls     b2
        lda     #4
b2      sta     N,u
b3      ldx     #SCORES
        ldy     #SC
b4      ldd     ,x++
        std     ,y++
        cmpy    #SC+20
        blo     b4
        rts

sending lda     FLD,u
        bne     field
        lda     ,x+
        bmi     code
        beq     ended
        stx     TX,u
        tfr     a,b
        lbra    send
ended   ldx     RET,u
        stx     TX,u
        ldx     #0
        stx     RET,u
        rts
code    stx     TX,u
        cmpa    #$84
        bhi     piece
        sta     FLD,u
        clra
        clrb
        std     PL,u             ; and DIG
        sta     NZ,u
        rts
piece   stx     RET,u
        cmpa    #$88
        bne     c1
        lda     #5              ; as many nulls as players
        ldb     N,u
        mul
        pshs    d
        ldd     #nulls+20
        subd    ,s++
        std     TX,u
        rts
c1      ldx     #p_head
        cmpa    #$85
        beq     c2
        ldx     #p_game
        cmpa    #$86
        beq     c2
        ldx     #p_tail
c2      stx     TX,u
        rts

field   cmpa    #$82
        blo     count
        beq     f_n
        cmpa    #$83
        bne     f_sc
        ldb     UP,u
        bra     one
f_n     ldb     N,u
one     clr     FLD,u
        addb    #'0
        lbra    send
f_sc    lda     DIG,u
        bpl     d1
        clr     DIG,u
        ldb     #',
        lbra    send
d1      lda     #5
        ldb     PL,u
        mul
        addd    #SC
        tfr     d,y
        ldb     #10
        bsr     digit
        cmpa    #10
        bne     d3
        lda     PL,u
        inca
        cmpa    N,u
        bhs     d2
        ldb     #$ff
        std     PL,u             ; and DIG: a comma next
        clr     NZ,u
        bra     d3
d2      clr     FLD,u
d3      cmpx    #0
        beq     out2
        tfr     x,d
        bra     send
count   ldy     #RAM+GAMES
        ldb     #4
        bsr     digit
        cmpa    #4
        beq     d2
        bra     d3

; the next digit of the number at Y, B digits long: X = the character, 0 for a leading zero; A = how many are done
digit   pshs    b
        ldb     DIG,u
        lsrb
        lda     b,y
        bcs     e1
        lsra
        lsra
        lsra
        lsra
e1      anda    #$0f
        tfr     a,b
        lda     DIG,u
        inca
        sta     DIG,u
        tstb
        bne     e2
        tst     NZ,u
        bne     e2
        cmpa    ,s
        beq     e2
        ldx     #0
        puls    b,pc
e2      inc     NZ,u
        addb    #'0
        pshs    a
        clra
        tfr     d,x
        puls    a
        puls    b,pc

; the character in B, 35 cycles a bit (34.7 is 57600 at 2 MHz)
send    lda     >SHADOW
        anda    #$ff-BIT
        pshs    a
        sta     >PORT           ; start bit
        ldy     #9              ; 4
        brn     *+2             ; 3
        nop                     ; 2
        nop                     ; 2
g1      orcc    #1              ; 3     ones follow the last bit: the stop bit
        rorb                    ; 2
        lda     #0              ; 2
        rora                    ; 2
        lsra                    ; 2
        lsra                    ; 2
        nop                     ; 2
        ora     ,s              ; 4
        sta     >PORT           ; 5
        brn     *+2             ; 3
        leay    -1,y            ; 5
        bne     g1              ; 3
        puls    a,pc
out2    rts

; $81 the game's number, $82 players, $83 player up, $84 the scores, $85-$87 a shared piece, $88 the nulls
p_head  fcb     10
        fcc     '{"source":"PAD score feed",'
        fcb     0
p_tail  fcc     ',"players":'
        fcb     $82
        fcc     ',"player":'
        fcb     $83
        fcc     ',"scores":['
        fcb     $84
        fcc     ']}'
        fcb     10,0
; LIVE is $85, or 0 to end these before they start: then only the final line is sent
s_start fcb     LIVE
        fcc     '"event":"game_start",'
        fcb     $86,$87,0
s_score fcb     LIVE
        fcc     '"event":"score",'
        fcb     $86,$87,0
s_over  fcb     $85,$86
        fcc     ',"game_type":null,"challenge":null,"time":null,"players":'
        fcb     $82
        fcc     ',"scores":['
        fcb     $84
        fcc     '],"insider":['
        fcb     $88
        fcc     ']}'
        fcb     10
s_end   fcb     LIVE
        fcc     '"event":"game_end",'
        fcb     $86,$87,0
nulls   fcc     'null,null,null,null'
        fcb     0
p_game  equ     *               ; the app adds: "game":"...","port":"...","game_number":  $81 0
