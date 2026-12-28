#!/bin/bash
# build.sh: inq-recorder for Android, with the NDK (r28c or newer); zlib is the NDK's own, linked in. First a test on this computer.
set -e; cd "$(dirname "$0")"; T=${NDK:?folder of the Android NDK}/toolchains/llvm/prebuilt/linux-x86_64
gcc -O2 -Wall -Wextra -fsanitize=address,undefined inq-recorder.c -o /tmp/inq-recorder-test -lz && python3 test.py /tmp/inq-recorder-test; rm -f /tmp/inq-recorder-test
$T/bin/aarch64-linux-android35-clang -O2 -Wall -Wextra -Werror inq-recorder.c -o inq-recorder $T/sysroot/usr/lib/aarch64-linux-android/libz.a
$T/bin/llvm-strip inq-recorder
