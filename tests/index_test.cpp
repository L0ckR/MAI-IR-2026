#include "index.h"
#include <limits.h>

static void check(bool result, const char *description) {
    if (!result) fail(description);
    printf("OK %s\n", description);
}

int main() {
    U32 values[] = {0, 1, 127, 128, 16383, 16384, 1u << 21, 1u << 28, UINT32_MAX};
    Buffer b{};
    for (U32 x : values) b.number(x, true);
    check(b.bytes.n == 24 && b.bytes.p[3] == 128 && b.bytes.p[4] == 1, "LEB128 boundaries");
    Reader r{b.bytes.p, b.bytes.p + b.bytes.n};
    for (U32 x : values) if (r.number(true) != x) fail("LEB128 round trip");
    check(r.p == r.end, "LEB128 round trip");
    b.bytes.clear();
    b.number(0x04030201, false);
    check(!memcmp(b.bytes.p, "\1\2\3\4", 4), "little endian");
    b.bytes.clear();
    int v[] = {3, 0, 6, 6, 2, 1};
    sort_items(v, 6, [](int x, int y) { return x < y; });
    for (int i = 1; i < 6; ++i) if (v[i] < v[i-1]) fail("sort");
    check(v[2] == 2 && v[5] == 6, "heap sort with ties");
    Index idx;
    char term[32];
    for (U32 i = 0; i < 10000; ++i) {
        snprintf(term, sizeof(term), "word%u", i);
        idx.lookup(term, true)->cf = i;
    }
    for (U32 i = 0; i < 10000; ++i) {
        snprintf(term, sizeof(term), "word%u", i);
        Term *t = idx.lookup(term);
        if (!t || t->cf != i) fail("hash lookup after resize");
    }
    check(!idx.lookup("unknown") && idx.terms.n == 10000, "hash collisions and resize");
}
