; The part of PAD's Whitestar score feed (PAD-2756) that asks the players for their initials, in the game's own task.
; It runs by the game's far call (jsr FAR; the address; the bank), from four places the app changes in the chip:
;   ask    at the end of a game, after the game's own high score and champion pages: asks "SEND SCORES?" (whitestar_question.asm), and
;          on yes opens the high score page for every player who has not had one, then sends a player_score line each
;          and the final line with the names
;   rank   the high score page is done, and its letters are about to go into the high score table
;   champ  a champion's page is done
;   limit  the high score page sets how long it stays open
; It can be in another bank than the feed, which reads text in its own bank only: text goes to it in pieces, in memory.
; The assembler is told (build.py), per game: RAM, CUR, SCORES as in whitestar_feed.asm, and
;   NAMES   64 bytes of its own     FAR, SLEEP  the game's far call and its pause (a byte behind it: 1/64 s each)
;   TYPING  its flags, bit 4: no new game now       PPTR, RPTR  where it keeps the page's player and rank: addresses
;   BUF, COUNT, TIMER  the page's letters, how many, its countdown     CHAMP, WHO  the champion's letters, and player
;   WHOSE  what the game runs before the page, where the page does not look up the player itself (else just an rts)
;   PAGE, PAGEB  the high score page: address, bank     TAIL  its end, behind the table     SKIP  where the stack has the
;   return address into it     RANKED  the place the page names     QUEST, QUESTB  the question: address, bank
TX      equ     RAM
SC      equ     RAM+18
ON      equ     RAM+10
N       equ     RAM+14
UP      equ     RAM+15
HOLD    equ     RAM+38          ; 1: the feed starts no line of its own
SAID    equ     RAM+39          ; 1: the final line has gone out
ASKED   equ     RAM+40          ; a bit for each player who had a page
OURS    equ     NAMES+40        ; 1: the page is open because of ask
PLAYER  equ     NAMES+41        ; for that page
RANK    equ     NAMES+42
PIECE   equ     NAMES+43        ; text on its way, 20 characters and a 0
YES     equ     NAMES+43        ; until then: the question's answer

        org     ORG
        lbra    ask
        lbra    h_rank
        lbra    h_champ
limit   tst     >OURS
        beq     l1
        ldx     #$4564          ; 45 seconds
l1      stx     >TIMER
        clr     >COUNT
        rts

h_rank  ldx     >PPTR
        ldb     ,x
        bsr     keep
        lda     >OURS
        bne     r1
        ldx     >RPTR
        lda     ,x
        deca
        rts
r1      ldx     #TAIL           ; no high score: leave the table alone
        fcb     $af,$e8,SKIP    ; stx SKIP,s
        rts

h_champ ldb     >WHO
        bsr     keep
        ldd     >BUF
        std     >CHAMP
        rts

; the letters just typed are player B's
keep    decb
        cmpb    #3
        bhi     k9
        pshs    b
        lda     #10
        mul
        addd    #NAMES
        tfr     d,x
        ldy     #BUF
        clrb
k1      lda     ,y+
        cmpb    >COUNT
        bhs     k2
        cmpa    #'Z             ; [ is the page's blank; the quote and what is below a space would spoil the line
        bhi     k2
        cmpa    #'"
        beq     k2
        cmpa    #$20
        bhs     k3
k2      lda     #$20
k3      sta     ,x+
        incb
        cmpb    #10
        blo     k1
        puls    b
        bsr     bitof
        ora     >ASKED
        sta     >ASKED
k9      rts

; A: player B's bit
bitof   lda     #1
o1      decb
        bmi     o2
        asla
        bra     o1
o2      rts

; The game's pause keeps 16 bytes of a task's stack and no more, and the page needs most of them: nothing of ours stays on it.
ask     lda     >CUR+2
        beq     done
        cmpa    #4
        bhi     done
        tst     >ON
        beq     done
        lda     >TYPING
        ora     #$10
        sta     >TYPING
        sta     >YES            ; a game without room for the question: the call is left out, and it is yes
        jsr     >FAR
        fdb     QUEST
        fcb     QUESTB
        clr     >PLAYER
        lda     >YES
        bne     q1
        inc     >SAID           ; no: the feed sends no final line
        clr     >ASKED
        bra     done
q1      ldb     >PLAYER
        bsr     bitof
        inc     >PLAYER
        bita    >ASKED
        bne     q2
        lda     #RANKED
        sta     >RANK
        ldx     #PLAYER
        stx     >PPTR
        leax    1,x
        stx     >RPTR
        sta     >OURS
        jsr     >FAR
        fdb     WHOSE
        fcb     PAGEB
        jsr     >FAR
        fdb     PAGE
        fcb     PAGEB
        clr     >OURS
q2      lda     >PLAYER
        cmpa    >CUR+2
        blo     q1
        bra     tell
done    lda     >TYPING
        anda    #$ef
        sta     >TYPING
        rts

tell    lda     #1
        sta     >HOLD
        lbsr    idle
        ldx     #SCORES
        ldy     #SC
t1      ldd     ,x++
        std     ,y++
        cmpy    #SC+20
        blo     t1
        lda     >CUR+2
        sta     >N
        clr     >UP
t2      inc     >UP
        leax    t_event,pcr
        lbsr    say
        leax    t_game,pcr
        lbsr    say
        leax    t_player,pcr
        bsr     say
        lbsr    score
        leax    t_initials,pcr
        bsr     say
        lbsr    name
        leax    t_scores,pcr
        bsr     say
        leax    t_end,pcr
        bsr     say
        lda     >UP
        cmpa    >N
        blo     t2
        leax    t_head,pcr
        bsr     say
        leax    t_game,pcr
        bsr     say
        leax    t_scores+1,pcr
        bsr     say
        ldx     #NAMES          ; did anybody type anything
        lda     >N
        ldb     #10
        mul
t3      lda     ,x+
        cmpa    #$20
        bhi     t4
        decb
        bne     t3
        bra     t6
t4      clr     >UP
        leax    t_names,pcr
t5      bsr     say
        inc     >UP
        bsr     name
        leax    t_next,pcr
        lda     >UP
        cmpa    >N
        blo     t5
        leax    t_last,pcr
        bsr     say
t6      leax    t_end,pcr
        bsr     say
        lda     #1
        sta     >SAID
        clr     >ASKED
        clr     >HOLD
        lbra    done

; the text at X, to its 0
say     ldy     #PIECE
        ldb     #20
s1      lda     ,x+
        sta     ,y+
        beq     send
        decb
        bne     s1
        clr     ,y
        bsr     send
        bra     say
send    pshs    x
        ldx     #PIECE
        stx     >TX
        bsr     idle
        puls    x,pc

idle    jsr     >SLEEP
        fcb     1
        ldx     >TX
        bne     idle
        rts

; player UP's name, without the spaces at the end
name    ldb     >UP
        decb
        lda     #10
        mul
        addd    #NAMES
        tfr     d,x
        ldb     #10
n1      decb
        bmi     n2
        lda     b,x
        cmpa    #$20
        bls     n1
n2      ldy     #PIECE
n3      tstb
        bmi     n4
        lda     ,x+
        sta     ,y+
        decb
        bra     n3
n4      clr     ,y
        bra     send

; and the score: 5 bytes of BCD
score   ldb     >UP
        decb
        lda     #5
        mul
        addd    #SC
        tfr     d,x
        ldy     #PIECE
        ldb     #5
e1      lda     ,x
        lsra
        lsra
        lsra
        lsra
        bsr     digit
        lda     ,x+
        anda    #$0f
        bsr     digit
        decb
        bne     e1
        cmpy    #PIECE
        bne     n4
        lda     #'0
        sta     ,y+
        bra     n4
digit   bne     g1
        cmpy    #PIECE          ; no zeros in front
        beq     g2
g1      adda    #'0
        sta     ,y+
g2      rts

; $82 to $88 are the feed's: see the end of whitestar_feed.asm
t_event fcb     $85
        fcc     '"event":"player_score",'
        fcb     0
t_head  fcb     $85,0
t_game  fcb     $86
        fcc     ',"game_type":null,"challenge":null,"time":null,"players":'
        fcb     $82,0
t_player fcc    ',"player":'
        fcb     $83
        fcc     ',"score":'
        fcb     0
t_initials fcc  ',"initials":"'
        fcb     0
t_scores fcc    '","scores":['
        fcb     $84
        fcc     '],"insider":['
        fcb     $88
        fcc     ']'
        fcb     0
t_names fcc     ',"names":["'
        fcb     0
t_next  fcc     '","'
        fcb     0
t_last  fcc     '"]'
        fcb     0
t_end   fcc     '}'
        fcb     10,0
