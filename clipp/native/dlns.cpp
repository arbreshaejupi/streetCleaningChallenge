// Deterministic large neighbourhood search (string removal + greedy insertion).
// No random numbers: every choice follows its own fixed Weyl sequence k*theta mod 1.
#include <algorithm>
#include <chrono>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <fstream>
#include <iostream>
#include <map>
#include <queue>
#include <sstream>
#include <string>
#include <vector>
using namespace std;
const int INF = 1 << 28, MAXR = 1024;
int N, M, T, C, DEP; double ALPHA;
struct Street { int a, b, dir, t, L, cat, req; };
vector<Street> st; vector<int> cap;
vector<int> D, DT, NXT;                      // distance, transposed distance, first street id towards target
struct Seq { uint64_t x, c; double next() { x += c; return (x >> 11) * 0x1.0p-53; }
    int range(int lo, int hi) { return lo + (int)(next() * (hi - lo + 1)); } };
const uint64_t ROOT[16] = {0x6a09e667f3bcc908,0xbb67ae8584caa73b,0x3c6ef372fe94f82b,0xa54ff53a5f1d36f1,0x510e527fade682d1,
 0x9b05688c2b3e6c1f,0x1f83d9abfb41bd6b,0x5be0cd19137e2179,0xcbbb9d5dc1059ed8,0x629a292a367cd507,0x9159015a3070dd17,
 0x152fecd8f70e5939,0x67332667ffc00b31,0x8eb44a8768581511,0xdb0c2e0d64f98fa7,0x47b5481dbefa4fa4};
struct Task { int id, t, no, s[2], e[2]; bool man; double best, dens; int far; };
vector<Task> task; int K;
vector<vector<double>> delta;                // [vehicle][task], -1e18 = not allowed
struct Route { int n = 0, time = 0; double val = 0; int seq[MAXR], s[MAXR], E[MAXR + 1], S[MAXR + 1], leg[MAXR + 1], e[MAXR]; };
void copyRoute(Route& a, const Route& b) { a.n = b.n; a.time = b.time; a.val = b.val; size_t z = (b.n + 1) * sizeof(int);
    memcpy(a.seq, b.seq, z); memcpy(a.s, b.s, z); memcpy(a.e, b.e, z); memcpy(a.E, b.E, z); memcpy(a.S, b.S, z); memcpy(a.leg, b.leg, z); }
void rebuild(Route& r, int v) { int p = DEP; r.time = 0; r.val = 0;
    for (int k = 0; k <= r.n; k++) { int q = k < r.n ? r.s[k] : DEP; r.E[k] = p; r.S[k] = q; r.leg[k] = D[p * N + q]; r.time += r.leg[k];
        if (k < r.n) { p = r.e[k]; r.time += task[r.seq[k]].t; r.val += delta[v][r.seq[k]]; } } }
void insertAt(Route& r, int v, int k, int j, int o, int added) {
    int s = task[j].s[o], e = task[j].e[o], m = r.n - k;
    memmove(r.seq + k + 1, r.seq + k, m * 4); memmove(r.s + k + 1, r.s + k, m * 4); memmove(r.e + k + 1, r.e + k, m * 4);
    memmove(r.E + k + 1, r.E + k, (m + 1) * 4); memmove(r.S + k + 1, r.S + k, (m + 1) * 4); memmove(r.leg + k + 1, r.leg + k, (m + 1) * 4);
    r.seq[k] = j; r.s[k] = s; r.e[k] = e; r.S[k] = s; r.E[k + 1] = e; r.leg[k] = D[r.E[k] * N + s]; r.leg[k + 1] = D[e * N + r.S[k + 1]];
    r.n++; r.time += added; r.val += delta[v][j]; }
int main(int argc, char** argv) {
    map<string, string> a; for (int i = 1; i < argc; i++) { string x = argv[i]; size_t p = x.find('='); a[x.substr(0, p)] = x.substr(p + 1); }
    auto num = [&](const char* k, double d) { return a.count(k) ? atof(a[k].c_str()) : d; };
    ifstream in(a["in"]); in >> N >> M >> T >> C >> DEP >> ALPHA; st.resize(M);
    for (auto& x : st) { char c; in >> x.a >> x.b >> x.dir >> x.t >> x.L >> c >> x.req; x.cat = c; }
    for (int i = 0; i < C; i++) { char c; in >> c; cap.push_back(c == 'S' ? 10 : c == 'M' ? 20 : 30); }
    D.assign(N * N, INF); DT = D; NXT.assign(N * N, -1);
    vector<vector<pair<int, int>>> radj(N); for (int j = 0; j < M; j++) { radj[st[j].b].push_back({st[j].a, j}); if (st[j].dir == 2) radj[st[j].a].push_back({st[j].b, j}); }
    for (int g = 0; g < N; g++) { priority_queue<pair<int, int>, vector<pair<int, int>>, greater<>> h; D[g * N + g] = 0; h.push({0, g});
        while (!h.empty()) { auto [d, u] = h.top(); h.pop(); if (d > D[u * N + g]) continue;
            for (auto [w, j] : radj[u]) if (d + st[j].t < D[w * N + g]) { D[w * N + g] = d + st[j].t; NXT[w * N + g] = j; h.push({D[w * N + g], w}); } } }
    for (int i = 0; i < N; i++) for (int j = 0; j < N; j++) DT[j * N + i] = D[i * N + j];
    double Lm = 0, Wm = 0; for (auto& x : st) if (x.cat != 'C') { Lm += x.L; Wm += (30 - x.req) * x.L / 1000.0; }
    auto dl = [&](int j, int q) { return ALPHA * st[j].L / Lm - (Wm > 0 ? (1 - ALPHA) * (q - st[j].req) * st[j].L / (1000 * Wm) : 0); };
    vector<int> idx(M, -1);
    for (int j = 0; j < M; j++) if (st[j].cat != 'C') { Task x; x.id = j; x.t = st[j].t; x.man = st[j].cat == 'M'; x.no = 0; x.best = -1e18;
        for (int q : cap) if (q >= st[j].req) x.best = max(x.best, dl(j, q));
        auto add = [&](int s, int e) { if (D[DEP * N + s] + x.t + D[e * N + DEP] <= T) { x.s[x.no] = s; x.e[x.no++] = e; } };
        add(st[j].a, st[j].b); if (st[j].dir == 2) add(st[j].b, st[j].a);
        if (!x.no || (!x.man && x.best <= 0)) continue;
        x.dens = x.best / x.t; x.far = D[DEP * N + x.s[0]]; idx[j] = task.size(); task.push_back(x); }
    K = task.size(); delta.assign(C, vector<double>(K, -1e18));
    double sumv = 0, sumt = 0; int nv = 0;
    for (int j = 0; j < K; j++) { for (int v = 0; v < C; v++) if (cap[v] >= st[task[j].id].req) { double d = dl(task[j].id, cap[v]); if (task[j].man || d > 0) delta[v][j] = d; }
        if (task[j].best > 0) { sumv += task[j].best; sumt += task[j].t; nv++; } }
    double meanv = nv ? sumv / nv : 1, md = nv ? sumv / sumt : 1; vector<double> lv(C); for (int v = 0; v < C; v++) lv[v] = md * num(cap[v] == 10 ? "l10" : cap[v] == 20 ? "l20" : "l30", num("lam", 0.3));
    // neighbour lists
    vector<int> adj(K * K);
    for (int j = 0; j < K; j++) { vector<pair<int, int>> o; for (int x = 0; x < K; x++) { int d = INF; if (x == j) d = -1; else
                for (int p = 0; p < task[j].no; p++) for (int q = 0; q < task[x].no; q++) d = min(d, min(D[task[j].e[p] * N + task[x].s[q]], D[task[x].e[q] * N + task[j].s[p]]));
            o.push_back({d, x}); } sort(o.begin(), o.end()); for (int x = 0; x < K; x++) adj[j * K + x] = o[x].second; }
    // start: a solution file in the competition format
    vector<Route> R(C), best(C), old(C); vector<int> where(K, -1);
    { ifstream f(a["start"]); string l; getline(f, l); for (int v = 0; v < C; v++) { getline(f, l); getline(f, l); istringstream p(l); vector<int> path; int x; while (p >> x) path.push_back(x);
            getline(f, l); istringstream c(l); vector<char> cl(M, 0); while (c >> x) cl[x] = 1;
            for (size_t i = 0; i + 1 < path.size(); i++) for (int j = 0; j < M; j++) if (cl[j] && ((st[j].a == path[i] && st[j].b == path[i + 1]) || (st[j].dir == 2 && st[j].b == path[i] && st[j].a == path[i + 1]))) {
                int t = idx[j]; if (t < 0 || where[t] >= 0 || delta[v][t] < -1e17) continue; Route& r = R[v]; r.seq[r.n] = t; r.s[r.n] = path[i]; r.e[r.n] = path[i + 1]; r.n++; where[t] = v; cl[j] = 0; } rebuild(R[v], v); } }
    int lack = 0; for (int j = 0; j < K; j++) lack += task[j].man && where[j] < 0; if (lack) { printf("start misses %d mandatory\n", lack); return 1; }
    Seq q[16]; int variant = num("variant", 0); for (int i = 0; i < 16; i++) q[i] = {(uint64_t)variant * 0x9E3779B97F4A7C15ull * (i + 1), ROOT[i] | 1};
    enum { SEED, NSTR, LEN, START, SPLIT, SPLITM, ORDER, ACC, BLINK, HASH, SPLITAT };
    long iters = num("it", 1e6); double T0 = num("t0", 3) * meanv, T1 = num("t1", 0.05) * meanv, cbar = num("cbar", 10), split = num("split", 0.5), blink = num("blink", 0.01); int Lmax = num("lmax", 10), sa = num("sa", 1);
    double fin = num("fin", 1), over = num("over", 0), beta0 = num("beta", 1), beta1 = num("beta1", num("beta", 1)), beta = beta0; int TX = (int)(T * (1 + over)); vector<double> lv0 = lv; long step = max(1L, iters / 200);
    auto cost = [&](int v, const Route& r) { return r.val - lv[v] * r.time - (r.time > T ? beta * lv0[v] * (r.time - T) : 0); };
    double base = 1 - ALPHA, cur = 0, val = 0; for (int v = 0; v < C; v++) { cur += cost(v, R[v]); val += R[v].val; }
    double bestv = val; for (int v = 0; v < C; v++) copyRoute(best[v], R[v]);
    printf("start %.6f\n", base + val);
    vector<int> uns, pool, removed; vector<char> ruined(C), changed(C), isold(K); vector<pair<double, int>> ord; vector<int> chl; int served = 0;
    for (int j = 0; j < K; j++) if (where[j] < 0) uns.push_back(j); else served++;
    long nextblink = 100; auto t0 = chrono::steady_clock::now(); long acc = 0;
    for (long it = 1; it <= iters; it++) {
        double temp = T0 * pow(T1 / T0, (double)it / iters);
        if (it % step == 0) { cur = 0; beta = beta0 * pow(beta1 / beta0, (double)it / iters); for (int v = 0; v < C; v++) { lv[v] = lv0[v] * (1 + (fin - 1) * it / iters); cur += cost(v, R[v]); } }
        fill(ruined.begin(), ruined.end(), 0); fill(changed.begin(), changed.end(), 0); chl.clear(); removed.clear();
        int seed = q[SEED].range(0, K - 1), used = 0; for (auto& r : R) used += r.n > 0;
        int lsm = max(1, min(Lmax, served / max(1, used))); double ksm = 4 * cbar / (1 + lsm) - 1; int ks = min(C, (int)(q[NSTR].next() * ksm + 1));
        for (int i = 0, z = 0; i < K && z < ks; i++) { int c = adj[seed * K + i], v = where[c]; if (v < 0 || ruined[v]) continue;
            Route& r = R[v]; copyRoute(old[v], r); ruined[v] = changed[v] = 1; chl.push_back(v); z++;
            int l = q[LEN].range(1, min(r.n, lsm)), p = 0; while (r.seq[p] != c) p++;
            int m = 0; if (l > 1 && l < r.n && q[SPLIT].next() < split) { m = 1; while (l + m < r.n && q[SPLITM].next() < 0.3) m++; }
            int w = l + m, f = q[START].range(max(0, p - w + 1), min(p, r.n - w)), ks0 = m ? f + q[SPLITAT].range(1, l - 1) : -1, k2 = 0;
            for (int k = 0; k < r.n; k++) { bool gone = k >= f && k < f + w && !(m && k >= ks0 && k < ks0 + m);
                if (gone) { removed.push_back(r.seq[k]); where[r.seq[k]] = -1; } else { r.seq[k2] = r.seq[k]; r.s[k2] = r.s[k]; r.e[k2] = r.e[k]; k2++; } }
            r.n = k2; rebuild(r, v); }
        // recreate
        ord.clear(); double u = q[ORDER].next(); int kind = u < 0.3 ? 0 : u < 0.65 ? 1 : u < 0.8 ? 2 : u < 0.92 ? 3 : 4; uint64_t mul = ((uint64_t)(q[HASH].next() * 9007199254740992.0) << 1) | 1;
        auto key = [&](int j) { const Task& x = task[j]; double b = x.man ? -1e9 : 0; return b + (kind == 0 ? (double)(((uint64_t)(j + 1) * mul * 0x9E3779B97F4A7C15ull) >> 40) * 1e-6 : kind == 1 ? -x.dens / (sumv / max(1.0, sumt)) : kind == 2 ? -(double)x.t / T : kind == 3 ? -(double)x.far / T : (double)x.far / T); };
        for (int j : removed) { ord.push_back({key(j), j}); isold[j] = 0; } for (int j : uns) { ord.push_back({key(j), j}); isold[j] = 1; }
        sort(ord.begin(), ord.end()); bool fail = false;
        for (auto& [kk, j] : ord) { const Task& x = task[j]; double bg = -1e18; int bv = -1, bk = 0, bo = 0, ba = 0;
            for (int v = 0; v < C; v++) { double d = delta[v][j]; if (d < -1e17 || (isold[j] && !ruined[v])) continue; Route& r = R[v]; int room = TX - r.time - x.t; if (room < 0) continue;
                for (int o = 0; o < x.no; o++) { const int *A = &DT[x.s[o] * N], *B = &D[x.e[o] * N]; int bc = INF, p = 0, n = r.n;
                    int skip = -1; nextblink -= n + 1; if (nextblink < 0 && blink > 0) { skip = -nextblink - 1; nextblink = 1 + (long)(q[BLINK].next() * 2 / blink); }
                    for (int k = 0; k <= n; k++) { int c = A[r.E[k]] + B[r.S[k]] - r.leg[k]; if (c < bc && k != skip) { bc = c; p = k; } }
                    if (bc <= room) { int nt = r.time + bc + x.t; double g = d - lv[v] * (bc + x.t); if (nt > T) g -= beta * lv0[v] * (nt - max(T, r.time)); if (g > bg) { bg = g; bv = v; bk = p; bo = o; ba = bc + x.t; } } } }
            if (bv >= 0 && (bg > 0 || x.man)) { if (!changed[bv]) { copyRoute(old[bv], R[bv]); changed[bv] = 1; chl.push_back(bv); } insertAt(R[bv], bv, bk, j, bo, ba); where[j] = bv; }
            else if (x.man) { fail = true; break; } }
        bool ok = !fail; double nc = cur, nval = val;
        if (ok) { for (int v : chl) { nc += cost(v, R[v]) - cost(v, old[v]); nval += R[v].val - old[v].val; }
            double thr = sa ? -temp * log(max(1e-12, q[ACC].next())) : temp; ok = nc > cur - thr; }
        if (ok) { acc++; cur = nc; val = nval; uns.clear(); served = 0; for (int j = 0; j < K; j++) if (where[j] < 0) uns.push_back(j); else served++;
            bool in = val > bestv + 1e-12; for (int v = 0; in && v < C; v++) in = R[v].time <= T; if (in) { bestv = val; for (int v = 0; v < C; v++) copyRoute(best[v], R[v]); } }
        else { for (int v : chl) { for (int k = 0; k < R[v].n; k++) where[R[v].seq[k]] = -1; } for (int v : chl) { copyRoute(R[v], old[v]); for (int k = 0; k < R[v].n; k++) where[R[v].seq[k]] = v; } }
        if (num("log", 0) && it % (iters / 10) == 0) printf("  %ld cur %.6f best %.6f acc %.3f\n", it, base + val, base + bestv, (double)acc / it), acc = acc;
    }
    double sec = chrono::duration<double>(chrono::steady_clock::now() - t0).count(); double w = 0, c = 0; for (int v = 0; v < C; v++) { w += best[v].time; for (int k = 0; k < best[v].n; k++) c += task[best[v].seq[k]].t; }
    printf("variant %d score %.10f  %.1fs %.0f it/s  accepted %.3f  cleaning %.3f driving %.3f idle %.3f\n", variant, base + bestv, sec, iters / sec, (double)acc / iters, c / T / C, (w - c) / T / C, 1 - w / T / C);
    ofstream out(a["out"]); out << C << "\n"; for (int v = 0; v < C; v++) { Route& r = best[v]; vector<int> path{DEP}; auto go = [&](int g) { while (path.back() != g) { int j = NXT[path.back() * N + g]; path.push_back(st[j].a == path.back() && (st[j].dir == 1 || true) && st[j].b != path.back() ? st[j].b : st[j].a); } };
        for (int k = 0; k < r.n; k++) { go(r.s[k]); path.push_back(r.e[k]); } go(DEP); out << path.size() - 1 << "\n"; for (size_t i = 0; i < path.size(); i++) out << (i ? " " : "") << path[i]; out << "\n"; for (int k = 0; k < r.n; k++) out << (k ? " " : "") << task[r.seq[k]].id; out << "\n"; }
}
