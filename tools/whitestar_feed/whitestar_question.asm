; "SEND SCORES?" NO / YES, before the initials (PAD-2823): the third piece of PAD's Whitestar score feed. The ask part of
; whitestar_initials.asm runs it by the game's far call; it leaves 1 (yes) or 0 (no, or nothing pressed for 20 s) in YES.
; It is shown on the operator menu's plain page, which looks the same on every title: two lines of 24 letters.
; The assembler is told (build.py), per game: NAMES, RAM and SLEEP as in whitestar_initials.asm, and
;   TUNE, TUNEN  what starts the high score page's music, and the A it wants
;   START   the column of the switches with the Start button, bit 5: 1 is pressed
;   QUEUE   the display's first mailbox: its length, 0 when it is free, then the command and the text
LEFT    equ     1               ; the flipper buttons, in $3000
RIGHT   equ     4
ENTER   equ     $20             ; and Start, in START
YES     equ     NAMES+43        ; the initials' PIECE, free until the lines go out
WAIT    equ     NAMES+44        ; what is left of the 20 s
CLOCK   equ     RAM+41          ; the feed's interrupt counts here, 976 a second: a SLEEP is longer when the game is busy
WAS     equ     NAMES+46        ; the buttons the last time
PASS    equ     NAMES+47        ; how much of CLOCK went by since the last time
DIRTY   equ     NAMES+48        ; not 0: draw it again
NOW     equ     NAMES+49
TURN    equ     NAMES+50        ; which of the two top lines: how long the first has been up
LAST    equ     NAMES+52        ; CLOCK the last time
SECOND  equ     976
ASKING  equ     SECOND*5/2      ; the first line is up this long,
BOTH    equ     SECOND*15/4     ; and the other until then

        org     ORG
        lda     #TUNEN
        jsr     >TUNE
        lda     #1
        sta     >YES
        sta     >DIRTY
        clr     >TURN
        clr     >TURN+1
        lbsr    passed
        lda     #$ff            ; what is held already is no answer
        sta     >WAS
again   ldx     #SECOND*20
        stx     >WAIT
loop    tst     >DIRTY
        beq     w1
        tst     >QUEUE
        bne     w1
        lbsr    draw
        clr     >DIRTY
w1      jsr     >SLEEP
        fcb     1
        bsr     passed
        clra
        addd    >TURN
        ldx     >TURN
        std     >TURN
        cmpd    #BOTH
        blo     k1
        clra
        clrb
        std     >TURN
        bra     turn
k1      cmpx    #ASKING
        bhs     keys
        cmpd    #ASKING
        blo     keys
turn    lda     #1
        sta     >DIRTY
keys    bsr     buttons
        ldb     >WAS
        sta     >WAS
        comb
        stb     >NOW
        anda    >NOW            ; those just pressed
        bita    #ENTER
        bne     taken
        bita    #LEFT
        bne     no
        bita    #RIGHT
        bne     yes
        bsr     spend
        bcc     loop
        clr     >YES
        bra     taken
no      clr     >YES
        bra     moved
yes     lda     #1
        sta     >YES
moved   lda     #1
        sta     >DIRTY
        bra     again
; the press that answers must not type a letter or start a game: wait for it to be let go, 2 s at most
taken   ldx     #SECOND*2
        stx     >WAIT
t1      jsr     >SLEEP
        fcb     1
        bsr     passed
        bsr     buttons
        bita    #ENTER
        beq     t2
        bsr     spend
        bcc     t1
t2      jsr     >SLEEP
        fcb     16
        rts

; B and PASS: the time since the last call
passed  ldb     >CLOCK
        tfr     b,a
        subb    >LAST
        sta     >LAST
        stb     >PASS
        rts
; takes that off WAIT; carry: there is none left
spend   ldd     >WAIT
        subb    >PASS
        sbca    #0
        std     >WAIT
        rts

buttons lda     >$3000
        coma
        anda    #LEFT+RIGHT
        ldb     >START
        andb    #ENTER
        stb     >NOW
        ora     >NOW
        rts

draw    ldx     #QUEUE+1
        ldd     #$1b95          ; page $95
        std     ,x++
        lda     #$20
        ldb     #48
d1      sta     ,x+
        decb
        bne     d1
        leay    ask,pcr
        ldx     >TURN
        cmpx    #ASKING
        blo     d2
        leay    press,pcr
d2      ldx     #QUEUE+3+6
        bsr     words
        ldx     #QUEUE+3+24+6
        leay    picks,pcr
        bsr     words
        ldd     #$3e3c      ; arrows around the one that is picked
        tst     >YES
        bne     d3
        sta     >QUEUE+3+24+6
        stb     >QUEUE+3+24+9
        bra     d4
d3      sta     >QUEUE+3+24+13
        stb     >QUEUE+3+24+17
d4      lda     #50             ; last: now the timer interrupt sends it
        sta     >QUEUE
        rts
words   ldb     #12
v1      lda     ,y+
        sta     ,x+
        decb
        bne     v1
        rts

ask     fcc     'SEND SCORES?'
press   fcc     'PRESS START '
picks   fcc     ' NO     YES '
