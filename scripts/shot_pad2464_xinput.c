/* stand-in xinput1_4: the pad's state is the file PAD_FAKE_PAD ("1 buttons lt rt"), rumble is appended to PAD_FAKE_RUMBLE */
#include <windows.h>
#include <stdio.h>
typedef struct {WORD b; BYTE lt, rt; SHORT a[4];} G; typedef struct {DWORD n; G g;} S; typedef struct {WORD l,h;} V;
__declspec(dllexport) DWORD WINAPI XInputGetState(DWORD i, S *s){
  char p[260],t[64]={0}; unsigned on=0,b=0,l=0,r=0; DWORD n=0; HANDLE f;
  if(i) return 1167;
  GetEnvironmentVariableA("PAD_FAKE_PAD",p,260);
  f=CreateFileA(p,GENERIC_READ,7,0,OPEN_EXISTING,0,0); if(f==INVALID_HANDLE_VALUE) return 1167;
  ReadFile(f,t,63,&n,0); CloseHandle(f);
  if(sscanf(t,"%u %u %u %u",&on,&b,&l,&r)!=4||!on) return 1167;
  ZeroMemory(s,sizeof *s); s->g.b=b; s->g.lt=l; s->g.rt=r; return 0; }
__declspec(dllexport) DWORD WINAPI XInputSetState(DWORD i, V *v){
  char p[260],t[80]; DWORD n; FILETIME ft; ULONGLONG q; HANDLE f;
  GetEnvironmentVariableA("PAD_FAKE_RUMBLE",p,260);
  GetSystemTimeAsFileTime(&ft); q=(((ULONGLONG)ft.dwHighDateTime<<32)|ft.dwLowDateTime)/10000-11644473600000ULL;
  f=CreateFileA(p,FILE_APPEND_DATA,7,0,OPEN_ALWAYS,0,0); n=sprintf(t,"%I64u %u %u\n",q,v->l,v->h); WriteFile(f,t,n,&n,0); CloseHandle(f); return 0; }
