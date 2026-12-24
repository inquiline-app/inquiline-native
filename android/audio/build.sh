set -e
cd /home/builder/gb/legacy-audio
BIN=$(ls -d /home/builder/gbos/ndk/*/toolchains/llvm/prebuilt/linux-x86_64/bin)
CC=$BIN/aarch64-linux-android35-clang
T=/home/builder/gb/legacy-audio/tinyalsa
INC=$T/include
# Link-time stand-in for the APEX's own libtinyalsav2.so (same sources, same soname).
$CC -O2 -fPIC -shared -I$INC -DTINYALSA_USES_PLUGINS $T/src/pcm.c $T/src/pcm_hw.c $T/src/pcm_plugin.c $T/src/mixer.c $T/src/mixer_hw.c $T/src/mixer_plugin.c $T/src/snd_card_plugin.c $T/src/limits.c $T/src/mac_card.c -o libtinyalsav2.so -Wl,-soname,libtinyalsav2.so -ldl -llog 2>&1 | grep -E "error" | head
FL="-O2 -fPIC -Wall -Wextra -Wno-unused-parameter -fvisibility=hidden -I$INC -I."
$CC $FL -shared -o libsndcardparser.so macspk_parser.c -Wl,-soname,libsndcardparser.so -llog
$CC $FL -ffast-math -shared -o libmacspk.so macspk.c -Wl,-soname,libmacspk.so -L. -ltinyalsav2 -llog -lm
$CC $FL -shared -o libmacmic.so macmic.c -Wl,-soname,libmacmic.so -L. -ltinyalsav2 -llog -lm
$CC $FL -o macjack macjack.c -L. -ltinyalsav2 -llog
$BIN/llvm-strip libsndcardparser.so libmacspk.so libmacmic.so libtinyalsav2.so macjack
$BIN/llvm-readelf -d libmacspk.so | grep NEEDED
$BIN/llvm-readelf --dyn-syms libmacspk.so libsndcardparser.so | grep -E "pcm_plugin_ops|snd_card_ops"
ls -la libmacspk.so libsndcardparser.so
