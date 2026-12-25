#!/bin/sh
# SPDX-License-Identifier: GPL-3.0-or-later
# Tap to power: the power chip's power-on hold as Settings saved it (tap_to_power in the menu's settings.txt, On when
# not there), written by pphold once per boot after the menu has drawn. boot.sh's services timer runs it at the settled
# record on images with pphold; the menu writes a change itself. Not before GAMES is mounted, so that an unread file
# never undoes a saved Off.
LIB=${PAPERPLANE_LIB:-/lib/paperplane}
. "$LIB/common.sh"

[ -e "$RUN_DIR/menu_first_draw" ] && [ ! -e "$RUN_DIR/power_hold" ] || exit 0
device_facts
[ -n "${PP_POWER_ON_HOLD_MS:-}" ] && is_mounted "$GAMES_MNT" || exit 0
ms=128
cr=$(printf '\r')
# As the menu reads it: the last tap_to_power line with on or off, spaces before the word and blanks after it.
f=$GAMES_MNT/PaperPlane/settings.txt
[ -r "$f" ] && while IFS= read -r line || [ -n "$line" ]; do
    case $line in tap_to_power=*) ;; *) continue ;; esac
    v=${line#tap_to_power=}
    while :; do case $v in ' '*) v=${v# } ;; *) break ;; esac; done
    while :; do case $v in *' '|*"$TAB"|*"$cr") v=${v%?} ;; *) break ;; esac; done
    case $v in on) ms=128 ;; off) ms=$PP_POWER_ON_HOLD_MS ;; esac
done <"$f"
{ "$PAPERPLANE_ROOT/usr/sbin/pphold" "$ms" 2>&1; echo "ms $ms exit $?"; } >"$RUN_DIR/power_hold.tmp"
mv -f "$RUN_DIR/power_hold.tmp" "$RUN_DIR/power_hold"
exit 0
