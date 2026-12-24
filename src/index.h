#pragma once
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

using Byte = unsigned char;
using U32 = uint32_t;
using U64 = uint64_t;
constexpr size_t WORD = 256;

[[noreturn]] void fail(const char *message);
double now();
FILE *open_file(const char *path, const char *mode);

// Growable buffer for trivially copyable records. No owning copies.
template<class T> struct Array {
    T *p;
    U32 n, cap;
    void append(T item) {
        if (n == cap) {
            if (cap >= (1u << 31)) fail("array size limit");
            cap = cap ? cap * 2 : 4;
            p = static_cast<T *>(realloc(p, sizeof(T) * cap));
            if (!p) fail("out of memory");
        }
        p[n++] = item;
    }
    void clear() { free(p); *this = {}; }
};

// In-place heap sort. before(a,b) means a should precede b.
template<class T, class Compare> void sort_items(T *p, U32 count, Compare before) {
    auto sift = [&](U32 i, U32 len) {
        while (i < len / 2) {
            U32 child = i * 2 + 1;
            if (child + 1 < len && before(p[child], p[child+1])) ++child;
            if (!before(p[i], p[child])) break;
            T temp = p[i]; p[i] = p[child]; p[child] = temp;
            i = child;
        }
    };
    for (U32 i = count / 2; i; --i) sift(i - 1, count);
    while (count > 1) {
        --count;
        T temp = p[count]; p[count] = p[0]; p[0] = temp;
        sift(0, count);
    }
}

struct Buffer {
    Array<Byte> bytes;
    void number(U32 value, bool packed);
};

struct Reader {
    const Byte *p, *end;
    const Byte *take(size_t n);
    U32 number(bool packed = false);
    const char *string();
};

struct Doc { const char *url, *title; };
struct Posting { U32 id, tf; };
struct Term {
    const char *word;
    Array<Posting> posts;
    Array<U32> gaps;
    U32 last_position;
    // On disk, doc IDs and frequencies precede the positional stream.
    Reader docs, positions;
    U32 df, cf;
};

struct Index {
    Array<Doc> docs{};
    Array<Term> terms{};
    U32 *slots = nullptr;
    U32 capacity = 0;
    bool packed = true, stemming = true;
    Byte *mapping = nullptr;
    size_t mapped = 0;
    Index() = default;
    Index(const Index &) = delete;
    ~Index();
    Term *lookup(const char *word, bool insert = false);
    void load(const char *path);
    void save(const char *path, bool compress);
    void zipf(const char *path);
    void scan() const;
};

void build(const char *input, const char *out, const char *raw, const char *freq, bool stem);
void search(Index &index, bool boolean, bool interactive, U32 offset, U32 limit);
