// Level of the microphone in dB, quietest tenth and middle of the 20 ms pieces; keeps no sound.
#include <aaudio/AAudio.h>
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
static int cmp(const void* a, const void* b) { double x = *(double*)a, y = *(double*)b; return (x > y) - (x < y); }
int main(int n, char** a) {
    AAudioStreamBuilder* b; AAudioStream* s; AAudio_createStreamBuilder(&b);
    AAudioStreamBuilder_setDirection(b, AAUDIO_DIRECTION_INPUT); AAudioStreamBuilder_setFormat(b, AAUDIO_FORMAT_PCM_I16);
    AAudioStreamBuilder_setSampleRate(b, 48000); AAudioStreamBuilder_setChannelCount(b, 1); AAudioStreamBuilder_setInputPreset(b, atoi(a[1]));
    int e = AAudioStreamBuilder_openStream(b, &s); if (e) { printf("open: %s\n", AAudio_convertResultToText(e)); return 1; }
    AAudioStream_requestStart(s); static double l[1000]; int c = 0; short x[960];
    for (int i = 0; i < 300; i++) { int got = AAudioStream_read(s, x, 960, 1000000000LL); if (got != 960 || i < 75) continue;
        double q = 1; for (int k = 0; k < 960; k++) q += (double)x[k] * x[k]; l[c++] = 10 * log10(q / 960); }
    AAudioStream_close(s); if (!c) { printf("no sound read\n"); return 1; }
    qsort(l, c, sizeof *l, cmp); printf("source %s: quiet %.1f dB, middle %.1f dB (%d pieces)\n", a[1], l[c / 10], l[c / 2], c);
}
