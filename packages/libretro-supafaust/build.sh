# Supafaust (Super Nintendo), the libretro core mednafen_supafaust_libretro.so, for one chip (tools/pkg.py:
# libretro-supafaust:rk3326, libretro-supafaust:h700).
. /in/packages/libretro/core.sh
unpack supafaust 'supafaust-*.tar.gz'; cd /build/supafaust
for p in /in/packages/libretro-supafaust/patches/[0-9][0-9][0-9][0-9]-*.patch; do
  patch -p1 < "$p" >> /out/supafaust-patch.log 2>&1 \
    || { cat /out/supafaust-patch.log; echo "FAILED supafaust: patch"; exit 1; }
done
if grep -qiE 'fuzz|offset|reject|fail' /out/supafaust-patch.log; then
  cat /out/supafaust-patch.log; echo "FAILED supafaust: patch"; exit 1; fi
run supafaust env CXXFLAGS="$CPU" make -j"$J" platform=unix GIT_VERSION=" 642d1d1"
check_flag supafaust; put mednafen_supafaust_libretro.so mednafen_supafaust_libretro.so
