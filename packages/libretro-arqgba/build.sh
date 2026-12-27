# arqGBA, the libretro core arq_gba_libretro.so, for one chip (tools/pkg.py: libretro-arqgba:rk3326, libretro-arqgba:h700):
# packages/libretro-arqgba/package.json. The helpers (unpack, sub, run, check_flag, put) are
# packages/libretro/core.sh's.
. /in/packages/libretro/core.sh
unpack arqgba 'arqgba-*.tar.gz'
sub arqgba 'arqgba_arqulators-*.tar.gz' arqulators
cd /build/arqgba
# The upstream zlib, static: the SDK has no zlib to build against.
run arqgba sh -c "cmake -S . -B build -DCMAKE_BUILD_TYPE=Release -DARQULATORS_STATIC_ZLIB=ON \
    -DCMAKE_C_FLAGS='$CPU' -DCMAKE_CXX_FLAGS='$CPU' && make -C build -j$J VERBOSE=1 arq_gba_libretro"
# Upstream builds without the recompiler, and says nothing, on a CPU name it does not know.
grep -q 'src/cpu/a64/backend.c' /out/arqgba.log || { echo "FAILED arqgba: no arm64 recompiler"; exit 1; }
check_flag arqgba; put build/arq_gba_libretro.so arq_gba_libretro.so
