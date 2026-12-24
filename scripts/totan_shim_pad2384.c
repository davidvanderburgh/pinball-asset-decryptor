/* The display of `pp` 0.992 (Tales of the Arabian Nights) with no graphics card: its drm_* functions are replaced
 * in memory by ones that draw into /fb.raw and save every 200th frame as /shots/NN.raw (1920 wide, RGB565).  The
 * offsets are that version's own.  Started by totan_boot_pad2384.sh.  The frames are still blank: this keeps its own
 * buffer number, where the original reads its device struct at +8 (back) and +12 (front). */
#define _GNU_SOURCE
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <stdlib.h>
#include <unistd.h>
#include <fcntl.h>
#include <sys/mman.h>
#define SZ (1920*1080*4)
static uint8_t *b; static int cur, n;
static int f_init(void){ int fd=open("/fb.raw",O_RDWR|O_CREAT|O_TRUNC,0666); ftruncate(fd,3*SZ); b=mmap(0,3*SZ,3,MAP_SHARED,fd,0); return 0; }
static void *f_get(int i){ return b+(size_t)(i>2||i<0?0:i)*SZ; }
static void *f_back(void){ return f_get(cur); }
static int shot; static void f_flip(void){ ++n; if(!(n%60)) dprintf(2,"PADFLIP %d\n",n);
 if(!(n%200)&&shot<12){ char p[40]; sprintf(p,"/shots/%02d.raw",shot++); int fd=open(p,O_WRONLY|O_CREAT|O_TRUNC,0666); write(fd,b+(size_t)cur*SZ,1920*1080*2); close(fd);} cur=(cur+1)%3; }
static void f_nop(void){}
static void patch(uintptr_t at, void *to){ uintptr_t p=at&~0xfffUL; uint32_t c[4]={0x58000050,0xd61f0200,0,0}; uint64_t t=(uint64_t)to; memcpy(c+2,&t,8);
 mprotect((void*)p,0x2000,7); memcpy((void*)at,c,16); __builtin___clear_cache((char*)at,(char*)at+16); mprotect((void*)p,0x2000,5); }
__attribute__((constructor)) static void go(void){
 char l[400],e[200]; ssize_t k=readlink("/proc/self/exe",e,199); (void)k; FILE*f=fopen("/proc/self/maps","r"); uintptr_t base=0;
 while(fgets(l,400,f)) if(strstr(l,"/pp/pp")){ base=strtoul(l,0,16); break; } fclose(f); if(!base) return;
 dprintf(2,"PADSHIM base %lx\n",(long)base);
 patch(base+0x16deec,f_init); patch(base+0x16de4c,f_get); patch(base+0x16ddfc,f_back); patch(base+0x16dc8c,f_flip); patch(base+0x16dea0,f_nop); patch(base+0x16e168,f_nop); patch(base+0x16e23c,f_nop); patch(base+0x16e204,f_nop);
}
