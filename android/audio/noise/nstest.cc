#include <cmath>
#include <cstdio>
#include <cstdint>
#include <cstdlib>
#include <ctime>
#include <vector>
#include <cstring>
extern "C" { void* macns_create(int,int); int macns_process(void*,int16_t*,size_t,bool); void macns_destroy(void*); }
int run(int F) {
    const int R = 48000, N = R * 12, B = F; std::vector<int16_t> in(N), out; std::vector<int> talk(N);
    unsigned s = 1; auto rnd = [&] { s = s * 1103515245 + 12345; return ((s >> 16) & 0x7fff) / 16384.0 - 1; };
    for (int i = 0; i < N; i++) { double t = double(i) / R, v = 0; talk[i] = fmod(t, 2) > 1.2 && t > 2;
        if (talk[i]) { double f = 140 + 25 * sin(t * 9), e = 0.5 + 0.5 * sin(t * 25); for (int h = 1; h < 20; h++) v += e * 5000 / h * sin(2 * M_PI * f * h * t); }
        in[i] = int16_t(v + 500 * rnd()); }
    out = in; void* n = macns_create(R, 1); if (!n) return 1; timespec a, b; clock_gettime(CLOCK_PROCESS_CPUTIME_ID, &a);
    int late = 0; for (int i = 0; i + B <= N; i += B) late = macns_process(n, &out[i], B, true);
    std::vector<int16_t> c(in.begin(), in.begin() + B), d = c; macns_process(n, d.data(), B, false); bool same = c == d;
    clock_gettime(CLOCK_PROCESS_CPUTIME_ID, &b); macns_destroy(n);
    auto rms = [&](std::vector<int16_t>& x, int want) { double q = 0; int c = 0; for (int i = R * 3; i < N; i++) if (talk[i] == want && talk[i - 9600] == want) { q += double(x[i]) * x[i]; c++; } return 20 * log10(sqrt(q / c)); };
    double cpu = (b.tv_sec - a.tv_sec) + (b.tv_nsec - a.tv_nsec) / 1e9;
    printf("%d frames, late %d, off untouched %d: noise %.1f -> %.1f dB, voice %.1f -> %.1f dB, cpu %.2f%% of one core\n", B, late, same, rms(in, 0), rms(out, 0), rms(in, 1), rms(out, 1), cpu / (N / R) * 100);
    return 0;
}
int main() { for (int f : {480, 1024, 4080, 333}) run(f); }
