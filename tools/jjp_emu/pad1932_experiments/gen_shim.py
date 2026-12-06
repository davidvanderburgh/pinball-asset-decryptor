rows = [r.strip() for r in open("/var/tmp/gottable.txt") if r.strip()]
ents = [r.split() for r in rows]
out = []
out.append("#define _GNU_SOURCE")
out.append("#include <stdio.h>")
out.append("#include <stdint.h>")
out.append("#include <string.h>")
out.append("struct ent { uintptr_t got; const char *lib; uintptr_t off; };")
out.append("static struct ent T[] = {")
for got, lib, off in ents:
    out.append('  {%sUL, "%s", %sUL},' % (got, lib, off))
out.append("};")
out.append("static const int N = sizeof(T)/sizeof(T[0]);")
out.append(r"""
static void pk_log(const char *s, long a, long b, long c) {
    FILE *lg = fopen("/jjpe/temp/padkeyfree.log", "a");
    if (!lg) lg = fopen("/tmp/padkeyfree.log", "a");
    if (lg) { char comm[64]; comm[0]=0; FILE*cf=fopen("/proc/self/comm","r");
        if(cf){ if(fgets(comm,sizeof comm,cf)){char*nl=comm;while(*nl&&*nl!='\n')nl++;*nl=0;} fclose(cf);}
        fprintf(lg, "%s pid=%ld comm=%s a=%ld b=%ld\n", s, (long)0, comm, a, b); fclose(lg); }
}
__attribute__((constructor(101)))
static void padkeyfree_fill(void) {
    FILE *f = fopen("/proc/self/maps", "r");
    if (!f) return;
    static char names[192][96];
    static uintptr_t bases[192];
    static uintptr_t rs[8192], re[8192];
    int nb = 0, nr = 0;
    char line[4096];
    while (fgets(line, sizeof line, f)) {
        const char *p = line; uintptr_t s = 0, e = 0; int any = 0;
        for (; *p; p++) { char c=*p; int d;
            if (c>='0'&&c<='9') d=c-'0'; else if (c>='a'&&c<='f') d=c-'a'+10; else break;
            s=s*16+d; any=1; }
        if (!any || *p != '-') continue;
        for (p++; *p; p++) { char c=*p; int d;
            if (c>='0'&&c<='9') d=c-'0'; else if (c>='a'&&c<='f') d=c-'a'+10; else break;
            e=e*16+d; }
        if (nr < 8192) { rs[nr]=s; re[nr]=e; nr++; }
        char *path=0;
        for (char *q=line; *q && *q!='\n'; q++) if (*q=='/'||*q=='[') { path=q; break; }
        if (!path) continue;
        char *nl=path; while(*nl&&*nl!='\n')nl++; *nl=0;
        const char *bn; if(path[0]=='[') bn=path; else { bn=strrchr(path,'/'); bn=bn?bn+1:path; }
        int j; for(j=0;j<nb;j++) if(!strcmp(names[j],bn)) break;
        if(j==nb){ if(nb<192){strncpy(names[nb],bn,95); names[nb][95]=0; bases[nb]=s; nb++;} }
        else if(s<bases[j]) bases[j]=s;
    }
    fclose(f);
    int gate=0; for(int k=0;k<nr;k++) if(rs[k]<=T[0].got && T[0].got<re[k]){gate=1;break;}
    if(!gate) return;   /* not the game process */
    int filled=0, missed=0, unmapped=0;
    for(int i=0;i<N;i++){
        int ok=0; for(int k=0;k<nr;k++) if(rs[k]<=T[i].got && T[i].got<re[k]){ok=1;break;}
        if(!ok){unmapped++; continue;}
        int j; for(j=0;j<nb;j++) if(!strcmp(names[j],T[i].lib)) break;
        if(j<nb){ *(volatile uintptr_t*)T[i].got = bases[j]+T[i].off; filled++; }
        else missed++;
    }
    pk_log("FILLED", filled, missed, unmapped);
}
""")
open("/var/tmp/padkeyfree_shim.c", "w").write("\n".join(out))
print("wrote FILL shim with", len(ents), "entries")
