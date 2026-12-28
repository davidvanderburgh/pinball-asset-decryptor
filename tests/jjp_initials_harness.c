/* PAD-2645: tools/jjp_emu/jjp_initials.c with the real mode runtime (jjpmodes.c), around a fake game played by a script on
 * stdin, a line a step:
 *
 *   start            a new game                  left | right   a flipper's press
 *   players <n>      how many play               press | action Start, the Action button (said when the game gets it)
 *   score <p> <v>    a player's score            typed <p> <X>  the game's own high score entry took X
 *   attract          the game is over            entering <0|1> the game's own high score entry is up
 *   diag             the service menu            wait <ms>
 *
 * The posts go to the listener in <folder>/scorefeed.cfg. The two waits are short, to test what no answer does. */
#define INI_ASK_MS  1500L
#define INI_TYPE_MS 1500L
#include "../tools/jjp_emu/jjpmodes.c"

static volatile int h_l, h_r, h_state = 2, h_entering, h_players = 1;
static long long h_score[5];
int left_down(void) __asm__("_Z28jjpe_is_left_flipper_pressedv");
int left_down(void) { return h_l; }
int right_down(void) __asm__("_Z29jjpe_is_right_flipper_pressedv");
int right_down(void) { return h_r; }
int state_now(void) __asm__("_Z14jjpe_state_getv");
int state_now(void) { return h_state; }
int entering(void) __asm__("_Z26jjpe_enter_initials_activev");
int entering(void) { return h_entering; }
static long long f_score(int p) { return p >= 1 && p <= 4 ? h_score[p] : 0; }
static int f_players(void) { return h_players; }
static int f_up(void) { return 1; }
static void b_start(unsigned a) { (void)a; lg("the game got Start"); }
static void b_action(unsigned a) { (void)a; lg("the game got Action"); }
struct sw { void *a, *b; void (*fire)(unsigned); } dswitch_start = { 0, 0, b_start }, dswitch_action_button = { 0, 0, b_action };

static void *h_frames(void *x)
{
    int was = 0;
    for (;; usleep(8000)) {
        pthread_mutex_lock(&mu);
        int up = ini_frame() ? ini.up * 10 + ini.player : 0;
        pthread_mutex_unlock(&mu);
        if (up != was) lg("SCREEN %s %d", (const char *[]){ "off", "ask", "type", "sent" }[up / 10], up % 10);
        was = up;
    }
    return x;
}

int main(int argc, char **argv)
{
    if (argc < 2) return 2;
    pthread_t t;
    char line[200], w[32];
    snprintf(moddir, sizeof moddir, "%s", argv[1]);
    load_modes();
    if (!feed_load(moddir)) return 3;
    feed_score_get = f_score; feed_player_up = f_up; feed_num_players = f_players; feed_state_get = state_now;
    pthread_create(&t, NULL, feed_thread, NULL);
    feed.armed = 1;
    ini_rows();
    for (int i = 0; i < ncc; i++) lg("ROW %s | %s | %s", cc_rows[i].key, cc_rows[i].label, cc_rows[i].help);
    ini_install();
    pthread_create(&t, NULL, h_frames, NULL);
    while (fgets(line, sizeof line, stdin)) {
        int a = 0; long long b = 0; char s[64] = "";
        *w = 0;
        sscanf(line, "%31s %d %lld", w, &a, &b);
        sscanf(line, "%*s %*d %63[^\n]", s);
        if (!strcmp(w, "wait")) { usleep((unsigned)a * 1000); continue; }
        lg("> %.*s", (int)strcspn(line, "\n"), line);
        if (!strcmp(w, "left")) { h_l = 1; usleep(40000); h_l = 0; usleep(40000); }
        else if (!strcmp(w, "right")) { h_r = 1; usleep(40000); h_r = 0; usleep(40000); }
        else if (!strcmp(w, "press")) { dswitch_start.fire(1); usleep(40000); }
        else if (!strcmp(w, "action")) { dswitch_action_button.fire(1); usleep(40000); }
        else if (!strcmp(w, "start")) { memset(h_score, 0, sizeof h_score); h_players = 1; h_state = 5; feed_hk_game_start(NULL); feed_hk_ball_start(NULL); }
        else if (!strcmp(w, "players")) h_players = a;
        else if (!strcmp(w, "score")) h_score[a] = b;
        else if (!strcmp(w, "typed")) ini_typed(a, s);
        else if (!strcmp(w, "entering")) h_entering = a;
        else if (!strcmp(w, "state")) h_state = a;
        else if (!strcmp(w, "diag")) feed_hk_diag(NULL);
        else if (!strcmp(w, "attract")) { h_state = 2; feed_hk_attract(NULL); }
    }
    usleep(300000);                     /* the last posts */
    return 0;
}
