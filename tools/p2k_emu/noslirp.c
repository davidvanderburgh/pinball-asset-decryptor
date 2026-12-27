/* noslirp.c - an empty libslirp.so.0 for the Pinball 2000 emulator (PAD-2571).
 *
 * The emulator's program is linked against QEMU's user network library, which
 * PAD-Runtime does not have, and will not start without it.  The rig gives the
 * machine no network, so none of these is ever called: they only have to
 * exist.  The names are the ones the program asks for (objdump -T).
 *
 *   gcc -shared -fPIC -O2 -s -nostdlib -Wl,-soname,libslirp.so.0 \
 *       -Wl,--version-script=noslirp.map -o prebuilt/libslirp.so.0 noslirp.c
 */
#define NONE(name) long name(void) { return 0; }
NONE(slirp_add_exec)
NONE(slirp_add_guestfwd)
NONE(slirp_add_hostxfwd)
NONE(slirp_cleanup)
NONE(slirp_connection_info)
NONE(slirp_handle_timer)
NONE(slirp_input)
NONE(slirp_new)
NONE(slirp_pollfds_fill)
NONE(slirp_pollfds_poll)
NONE(slirp_remove_hostxfwd)
NONE(slirp_socket_can_recv)
NONE(slirp_socket_recv)
NONE(slirp_state_load)
NONE(slirp_state_save)
NONE(slirp_state_version)
