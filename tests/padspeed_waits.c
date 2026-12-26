#define _GNU_SOURCE
#include <errno.h>
#include <poll.h>
#include <pthread.h>
#include <semaphore.h>
#include <signal.h>
#include <stdio.h>
#include <string.h>
#include <sys/epoll.h>
#include <sys/select.h>
#include <sys/syscall.h>
#include <sys/time.h>
#include <sys/timerfd.h>
#include <time.h>
#include <unistd.h>
static double raw(void){struct timespec t;long r;__asm__ volatile("syscall":"=a"(r):"0"(228L),"D"(1L),"S"(&t):"rcx","r11","memory");return t.tv_sec*1e3+t.tv_nsec/1e6;}
static double seen(void){struct timespec t;clock_gettime(CLOCK_MONOTONIC,&t);return t.tv_sec*1e3+t.tv_nsec/1e6;}
static void add(struct timespec*t,long ms){t->tv_nsec+=ms*1000000L;while(t->tv_nsec>=1000000000L){t->tv_nsec-=1000000000L;t->tv_sec++;}}
#define T(name,expr) do{double a=raw(),b=seen();expr;printf("%-22s wall %6.0f game %6.0f\n",name,raw()-a,seen()-b);fflush(stdout);}while(0)
int main(void){
 usleep(300000);
 pthread_mutex_t m=PTHREAD_MUTEX_INITIALIZER;pthread_cond_t c=PTHREAD_COND_INITIALIZER,cm;pthread_condattr_t ca;
 pthread_condattr_init(&ca);pthread_condattr_setclock(&ca,CLOCK_MONOTONIC);pthread_cond_init(&cm,&ca);
 sem_t s;sem_init(&s,0,0);struct timespec t;struct timeval tv={0,400000};int ep=epoll_create1(0);struct epoll_event ev;
 pthread_mutex_lock(&m);
 T("usleep",usleep(400000));
 T("nanosleep",({t=(struct timespec){0,400000000};nanosleep(&t,0);}));
 T("clock_nanosleep abs",({clock_gettime(CLOCK_MONOTONIC,&t);add(&t,400);clock_nanosleep(CLOCK_MONOTONIC,TIMER_ABSTIME,&t,0);}));
 T("cond real",({clock_gettime(CLOCK_REALTIME,&t);add(&t,400);pthread_cond_timedwait(&c,&m,&t);}));
 T("cond mono",({clock_gettime(CLOCK_MONOTONIC,&t);add(&t,400);pthread_cond_timedwait(&cm,&m,&t);}));
 T("cond clockwait",({clock_gettime(CLOCK_MONOTONIC,&t);add(&t,400);pthread_cond_clockwait(&c,&m,CLOCK_MONOTONIC,&t);}));
 T("sem_timedwait",({clock_gettime(CLOCK_REALTIME,&t);add(&t,400);sem_timedwait(&s,&t);}));
 T("poll",poll(0,0,400));
 T("select",select(0,0,0,0,&tv));
 T("epoll",epoll_wait(ep,&ev,1,400));
 T("timerfd",({int f=timerfd_create(CLOCK_MONOTONIC,0);struct itimerspec i={{0,0},{0,400000000}};timerfd_settime(f,0,&i,0);unsigned long long n;(void)!read(f,&n,8);close(f);}));
 T("gettimeofday",({struct timeval a,b;gettimeofday(&a,0);do gettimeofday(&b,0);while((b.tv_sec-a.tv_sec)*1000+(b.tv_usec-a.tv_usec)/1000<400);}));
 return 0;}
