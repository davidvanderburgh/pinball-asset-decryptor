rows = [r.strip() for r in open("/var/tmp/gottable.txt") if r.strip()]
ents = [r.split() for r in rows]
o = []
o.append(r"""
/* Freestanding DT_PREINIT_ARRAY payload: fills the envelope's library GOT from
   base+offset, before any library init. Raw syscalls only (no libc at preinit).
   Non-PIE, linked at a fixed base, so absolute addresses are fine. */
static long scall(long n, long a, long b, long c) {
    long r; register long r10 asm("r10") = 0;
    asm volatile("syscall" : "=a"(r) : "a"(n), "D"(a), "S"(b), "d"(c), "r"(r10)
                 : "rcx", "r11", "memory");
    return r;
}
static long scall4(long n, long a, long b, long c, long d) {
    long r; register long r10 asm("r10") = d;
    asm volatile("syscall" : "=a"(r) : "a"(n), "D"(a), "S"(b), "d"(c), "r"(r10)
                 : "rcx", "r11", "memory");
    return r;
}
static int streq(const char *a, const char *b){ while(*a && *a==*b){a++;b++;} return *a==*b; }
static int wrnum(char *o, long v){ char t[24]; int i=0,j=0; if(v==0){o[0]='0';return 1;}
    if(v<0){o[j++]='-';v=-v;} while(v){t[i++]='0'+v%10;v/=10;} while(i)o[j++]=t[--i]; return j; }
static int wrhex(char *o, unsigned long v){ const char*h="0123456789abcdef"; char t[18]; int i=0,j=0;
    if(v==0){o[0]='0';return 1;} while(v){t[i++]=h[v&15];v>>=4;} while(i)o[j++]=t[--i]; return j; }

static void seg_restorer(void){ asm volatile("movq $15,%rax\n\tsyscall"); }
static void seg_handler(int sig, void *si, void *uc){
    unsigned long addr = *(unsigned long*)((char*)si + 16);
    unsigned long rip  = *(unsigned long*)((char*)uc + 168);
    long lf = scall(2,(long)"/jjpe/temp/padkeyfree.log",0x441,0x1a4);
    if (lf < 0) lf = scall(2,(long)"/tmp/padkeyfree.log",0x441,0x1a4);
    unsigned long rsp = *(unsigned long*)((char*)uc + 160);
    unsigned long rbp = *(unsigned long*)((char*)uc + 120);
    if (lf >= 0){ char b[96]; int i=0; const char*p="SEGV rip=0x"; while(*p)b[i++]=*p++;
        i+=wrhex(b+i,rip); const char*q=" addr=0x"; while(*q)b[i++]=*q++; i+=wrhex(b+i,addr);
        b[i++]='\n'; scall(1,lf,(long)b,i);
        /* stack scan: log return addresses that land anywhere in the game image */
        for (int k=0;k<160;k++){ unsigned long w=((unsigned long*)rsp)[k];
            if (w>=0x400000UL && w<0x2a64000UL){ char c[48]; int j=0; const char*r="  caller=0x";
                while(*r)c[j++]=*r++; j+=wrhex(c+j,w); c[j++]='\n'; scall(1,lf,(long)c,j); } }
        { char c[64]; int j=0; const char*r="  rsp=0x"; while(*r)c[j++]=*r++; j+=wrhex(c+j,rsp);
          const char*t=" top="; while(*t)c[j++]=*t++; j+=wrhex(c+j,((unsigned long*)rsp)[0]);
          c[j++]='\n'; scall(1,lf,(long)c,j); }
        /* RBP frame-chain walk: real return addresses */
        { unsigned long fp=rbp;
          for (int k=0;k<12 && fp>=0x1000;k++){
              unsigned long ra=((unsigned long*)fp)[1];
              char c[48]; int j=0; const char*r="  frame=0x"; while(*r)c[j++]=*r++;
              j+=wrhex(c+j,ra); c[j++]='\n'; scall(1,lf,(long)c,j);
              fp=((unsigned long*)fp)[0];
          } }
        scall(3,lf,0,0); }
    scall(60,139,0,0);
}
static void install_segv(void){
    unsigned long sa[4];
    sa[0]=(unsigned long)seg_handler;
    sa[1]=0x4u|0x4000000u;              /* SA_SIGINFO | SA_RESTORER */
    sa[2]=(unsigned long)seg_restorer;
    sa[3]=0;
    scall4(13, 11, (long)sa, 0, 8);     /* rt_sigaction(SIGSEGV,&sa,0,8) */
}
struct ent { unsigned long got; const char *lib; unsigned long off; };
""")
o.append("static const struct ent T[] = {")
for got, lib, off in ents:
    o.append('  {%sUL, "%s", %sUL},' % (got, lib, off))
o.append("};")
o.append("static const int N = sizeof(T)/sizeof(T[0]);")
o.append(r"""
static char buf[1<<20];
static char names[256][64];
static unsigned long bases[256];
static unsigned long rs[4096], re[4096];

void payload_entry(void) {
    long fd = scall(2, (long)"/proc/self/maps", 0, 0);
    if (fd < 0) return;
    long total = 0;
    for (;;) {
        long r = scall(0, fd, (long)(buf + total), (long)(sizeof(buf) - 1 - total));
        if (r <= 0) break;
        total += r;
        if (total >= (long)sizeof(buf) - 1) break;
    }
    scall(3, fd, 0, 0);
    buf[total] = 0;
    int nb = 0, nr = 0;
    char *p = buf;
    while (*p) {
        unsigned long s = 0, e = 0; int any = 0;
        while (*p) { char c=*p; int d;
            if (c>='0'&&c<='9') d=c-'0'; else if (c>='a'&&c<='f') d=c-'a'+10; else break;
            s=s*16+d; p++; any=1; }
        if (any && *p=='-') { p++; while (*p){ char c=*p; int d;
            if (c>='0'&&c<='9') d=c-'0'; else if (c>='a'&&c<='f') d=c-'a'+10; else break;
            e=e*16+d; p++; } }
        char *q = p, *path = 0;
        while (*q && *q!='\n') { if (*q=='/'||*q=='[') { path=q; break; } q++; }
        char *le = q; while (*le && *le!='\n') le++;
        if (any && nr<4096) { rs[nr]=s; re[nr]=e; nr++; }
        if (path) {
            char save=*le; *le=0;
            const char *bn = path;
            if (path[0] != '[') { for (char *x=path; *x; x++) if (*x=='/') bn=x+1; }
            int j; for (j=0;j<nb;j++) if (streq(names[j], bn)) break;
            if (j==nb) { if (nb<256){ int k=0; while (bn[k]&&k<63){names[nb][k]=bn[k];k++;} names[nb][k]=0; bases[nb]=s; nb++; } }
            else if (s<bases[j]) bases[j]=s;
            *le=save;
        }
        p = le; if (*p=='\n') p++;
    }
    int gate=0; for (int k=0;k<nr;k++) if (rs[k]<=T[0].got && T[0].got<re[k]) { gate=1; break; }
    if (!gate) return;   /* only the game process has the envelope GOT mapped */
    int filled=0, missed=0, unmapped=0;
    unsigned long miss_got[8]; const char *miss_lib[8];
    for (int i=0;i<N;i++) {
        int ok=0; for (int k=0;k<nr;k++) if (rs[k]<=T[i].got && T[i].got<re[k]) { ok=1; break; }
        if (!ok) { unmapped++; continue; }
        if (T[i].lib[0] == '@') { *(volatile unsigned long*)T[i].got = T[i].off; filled++; continue; }
        int j; for (j=0;j<nb;j++) if (streq(names[j], T[i].lib)) break;
        if (j<nb) { *(volatile unsigned long*)T[i].got = bases[j]+T[i].off; filled++; }
        else { if (missed<8){ miss_got[missed]=T[i].got; miss_lib[missed]=T[i].lib; } missed++; }
    }
    long lf = scall(2, (long)"/jjpe/temp/padkeyfree.log", 0x441, 0x1a4);
    if (lf < 0) lf = scall(2, (long)"/tmp/padkeyfree.log", 0x441, 0x1a4);
    if (lf >= 0) {
        char ob[96]; int oi=0;
        const char *pre="PREINIT filled="; for (int i=0;pre[i];i++) ob[oi++]=pre[i];
        oi += wrnum(ob+oi, filled);
        ob[oi++]=' '; ob[oi++]='m'; ob[oi++]='='; oi += wrnum(ob+oi, missed);
        ob[oi++]=' '; ob[oi++]='u'; ob[oi++]='='; oi += wrnum(ob+oi, unmapped);
        ob[oi++]=' '; ob[oi++]='l'; ob[oi++]='='; oi += wrnum(ob+oi, nb);
        ob[oi++]='\n';
        scall(1, lf, (long)ob, oi);
        int mm = missed < 8 ? missed : 8;
        for (int k=0;k<mm;k++){ char mb[128]; int mi=0;
            const char*ms="  MISS got=0x"; for(int i=0;ms[i];i++) mb[mi++]=ms[i];
            mi += wrhex(mb+mi, miss_got[k]);
            mb[mi++]=' '; mb[mi++]='l'; mb[mi++]='i'; mb[mi++]='b'; mb[mi++]='=';
            const char*L=miss_lib[k]; for(int i=0;L[i]&&i<80;i++) mb[mi++]=L[i];
            mb[mi++]='\n'; scall(1, lf, (long)mb, mi); }
        scall(3, lf, 0, 0);
    }
    install_segv();
}
""")
open("/var/tmp/padfiller.c", "w").write("\n".join(o))
print("wrote /var/tmp/padfiller.c with", len(ents), "GOT entries")
