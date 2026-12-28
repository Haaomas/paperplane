# arqSNES, the libretro core arq_snes_libretro.so, for one chip (tools/pkg.py: libretro-arqsnes:rk3326, libretro-arqsnes:h700):
# packages/libretro-arqsnes/package.json. The helpers (unpack, sub, run, check_flag, put) are
# packages/libretro/core.sh's.
. /in/packages/libretro/core.sh
unpack arqsnes 'arqsnes-*.tar.gz'
sub arqsnes 'arqsnes_arqulators-*.tar.gz' arqulators
cd /build/arqsnes
for p in /in/packages/libretro-arqsnes/patches/[0-9][0-9][0-9][0-9]-*.patch; do
  patch -p1 < "$p" >> /out/arqsnes-patch.log 2>&1 \
    || { cat /out/arqsnes-patch.log; echo "FAILED arqsnes: patch"; exit 1; }
done
if grep -qiE 'fuzz|offset|reject|fail' /out/arqsnes-patch.log; then
  cat /out/arqsnes-patch.log; echo "FAILED arqsnes: patch"; exit 1; fi
# The software renderer only. The upstream zlib, static: the SDK has no zlib to build against.
run arqsnes sh -c "cmake -S . -B build -DCMAKE_BUILD_TYPE=Release -DARQ_SNES_GPU=OFF -DARQULATORS_STATIC_ZLIB=ON \
    -DCMAKE_C_FLAGS='$CPU' -DCMAKE_CXX_FLAGS='$CPU' && make -C build -j$J VERBOSE=1 arq_snes_libretro"
# Upstream builds without the recompiler, and says nothing, on a CPU name it does not know.
grep -q 'gsu_jit/a64/backend.c' /out/arqsnes.log || { echo "FAILED arqsnes: no arm64 recompiler"; exit 1; }
check_flag arqsnes; put build/arq_snes_libretro.so arq_snes_libretro.so
