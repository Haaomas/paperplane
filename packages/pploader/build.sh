# pploader, the in-place upgrade of the boot loader's first stage (packages/pploader/pploader.c, with ppupdate's
# sha256.h): a static aarch64 musl program. Runs in the musl SDK (tools/pkg.py: /in the inputs, /out the output). Fixed
# paths, stripped, no build id: a rebuild gives the same bytes.
set -eu
cp /in/packages/pploader/pploader.c /in/packages/ppupdate/sha256.h /tmp/
cd /tmp
gcc -std=gnu11 -Os -mcpu=cortex-a53 -Wall -Wextra -Werror -static -no-pie -fno-pie \
  -ffunction-sections -fdata-sections -Wl,--gc-sections -Wl,--build-id=none -s \
  -o /out/pploader pploader.c
apk info -v 2>/dev/null | grep -E "^(gcc|musl|musl-dev|binutils)-[0-9]" | sort >/out/toolchain.txt
gcc --version | head -1 >>/out/toolchain.txt
