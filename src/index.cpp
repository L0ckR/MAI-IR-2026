#include "index.h"
#include "text.h"
#include <sys/mman.h>
#include <sys/stat.h>
#include <time.h>

[[noreturn]] void fail(const char *message) {
    fprintf(stderr, "ir: %s\n", message);
    exit(1);
}

double now() {
    timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return ts.tv_sec + ts.tv_nsec / 1e9;
}

FILE *open_file(const char *path, const char *mode) {
    FILE *f = fopen(path, mode);
    if (!f) { perror(path); exit(1); }
    return f;
}

void Buffer::number(U32 x, bool packed) {
    if (packed) {
        while (x >= 128) {
            bytes.append((x & 127) | 128);
            x >>= 7;
        }
        bytes.append(x);
    } else {
        for (int i = 0; i < 4; ++i) {
            bytes.append(x & 255);
            x >>= 8;
        }
    }
}

const Byte *Reader::take(size_t n) {
    if (n > size_t(end - p)) fail("truncated index");
    const Byte *start = p;
    p += n;
    return start;
}

U32 Reader::number(bool packed) {
    if (!packed) {
        const Byte *s = take(4);
        return s[0] | (U32(s[1]) << 8) | (U32(s[2]) << 16) | (U32(s[3]) << 24);
    }
    U32 x = 0;
    for (int shift = 0; shift <= 28; shift += 7) {
        Byte b = *take(1);
        if (shift == 28 && b > 15) fail("integer overflow in index");
        x |= U32(b & 127) << shift;
        if (!(b & 128)) return x;
    }
    fail("invalid variable-length integer");
}

const char *Reader::string() {
    U32 size = number();
    const Byte *start = take(size);
    if (!size || start[size-1] || memchr(start, 0, size-1)) fail("bad string");
    return reinterpret_cast<const char *>(start);
}

static U32 hash_word(const char *s) {
    U32 h = 2166136261u;
    while (*s) h = (h ^ Byte(*s++)) * 16777619u;
    return h;
}

static U32 find_slot(U32 *slots, U32 cap, const Term *terms, const char *word) {
    U32 slot = hash_word(word) & (cap - 1);
    while (slots[slot] && strcmp(terms[slots[slot]-1].word, word))
        slot = (slot + 1) & (cap - 1);
    return slot;
}

Term *Index::lookup(const char *word, bool insert) {
    if (insert && terms.n >= capacity * 0.7) {
        if (capacity >= (1u << 31)) fail("dictionary size limit");
        capacity = capacity ? 2 * capacity : 1024;
        free(slots);
        slots = static_cast<U32 *>(calloc(capacity, sizeof(U32)));
        if (!slots) fail("out of memory");
        for (U32 i = 0; i < terms.n; ++i)
            slots[find_slot(slots, capacity, terms.p, terms.p[i].word)] = i + 1;
    }
    if (!capacity) return nullptr;
    U32 slot = find_slot(slots, capacity, terms.p, word);
    if (!slots[slot]) {
        if (!insert) return nullptr;
        Term t{};
        t.word = mapping ? word : strdup(word);
        if (!t.word) fail("out of memory");
        terms.append(t);
        slots[slot] = terms.n;
    }
    return &terms.p[slots[slot]-1];
}

Index::~Index() {
    if (mapping) munmap(mapping, mapped);
    else {
        for (U32 i = 0; i < docs.n; ++i) {
            free((void *)docs.p[i].url);
            free((void *)docs.p[i].title);
        }
        for (U32 i = 0; i < terms.n; ++i) {
            free((void *)terms.p[i].word);
            terms.p[i].posts.clear();
            terms.p[i].gaps.clear();
        }
    }
    free(slots);
    terms.clear();
    docs.clear();
}

static void write32(FILE *f, U32 x) {
    const Byte s[] = {Byte(x), Byte(x >> 8), Byte(x >> 16), Byte(x >> 24)};
    fwrite(s, 1, 4, f);
}

static void write_string(FILE *f, const char *s) {
    size_t n = strlen(s) + 1;
    if (n > UINT32_MAX) fail("string too long");
    write32(f, n);
    fwrite(s, 1, n, f);
}

void Index::save(const char *path, bool compress) {
    double start = now();
    FILE *f = open_file(path, "wb");
    fwrite("IR26", 1, 4, f);
    write32(f, 1);
    write32(f, compress | (stemming << 1));
    write32(f, docs.n);
    write32(f, terms.n);
    for (U32 i = 0; i < docs.n; ++i) {
        write_string(f, docs.p[i].url);
        write_string(f, docs.p[i].title);
    }
    Buffer block{};
    U64 doc_bytes = 0, position_bytes = 0;
    for (U32 i = 0; i < terms.n; ++i) {
        Term &t = terms.p[i];
        block.bytes.n = 0;
        U32 prev = 0;
        for (U32 j = 0; j < t.posts.n; ++j) {
            Posting post = t.posts.p[j];
            block.number(post.id - prev, compress);
            block.number(post.tf, compress);
            prev = post.id;
        }
        U32 split = block.bytes.n;
        for (U32 j = 0; j < t.gaps.n; ++j) block.number(t.gaps.p[j], compress);
        write_string(f, t.word);
        write32(f, t.posts.n);
        write32(f, t.gaps.n);
        write32(f, split);
        write32(f, block.bytes.n - split);
        fwrite(block.bytes.p, 1, block.bytes.n, f);
        doc_bytes += split;
        position_bytes += block.bytes.n - split;
    }
    block.bytes.clear();
    if (ferror(f) || fclose(f)) fail("index write failed");
    printf("%s_doc_bytes=%lu %s_pos_bytes=%lu %s_write_s=%.6f\n",
        compress ? "vb" : "raw", doc_bytes, compress ? "vb" : "raw", position_bytes,
        compress ? "vb" : "raw", now() - start);
}

void Index::load(const char *path) {
    FILE *f = open_file(path, "rb");
    struct stat info{};
    if (fstat(fileno(f), &info) || info.st_size < 20) fail("invalid index size");
    mapped = info.st_size;
    mapping = (Byte *)mmap(nullptr, mapped, PROT_READ, MAP_PRIVATE, fileno(f), 0);
    fclose(f);
    if (mapping == MAP_FAILED) fail("cannot map index");
    Reader r{mapping, mapping + mapped};
    if (memcmp(r.take(4), "IR26", 4) || r.number() != 1) fail("invalid index version");
    U32 flags = r.number();
    if (flags > 3) fail("unknown flags");
    packed = flags & 1;
    stemming = flags & 2;
    U32 nd = r.number(), nt = r.number();
    for (U32 i = 0; i < nd; ++i) docs.append({r.string(), r.string()});
    for (U32 i = 0; i < nt; ++i) {
        Term *t = lookup(r.string(), true);
        if (t->df) fail("duplicate term");
        t->df = r.number();
        t->cf = r.number();
        U32 ds = r.number(), ps = r.number();
        if (!t->df || t->df > nd || t->cf < t->df) fail("bad frequency");
        t->docs = {r.take(ds), r.p};
        t->positions = {r.take(ps), r.p};
    }
    if (r.p != r.end) fail("trailing data");
}

void Index::zipf(const char *path) {
    Array<Term *> order{};
    for (U32 i = 0; i < terms.n; ++i) order.append(&terms.p[i]);
    sort_items(order.p, order.n, [](Term *a, Term *b) {
        return a->gaps.n != b->gaps.n ? a->gaps.n > b->gaps.n : strcmp(a->word,b->word) < 0;
    });
    FILE *f = open_file(path, "w");
    fprintf(f, "rank\tterm\tcf\tdf\tzipf\n");
    for (U32 i = 0; i < order.n; ++i) {
        Term *t = order.p[i];
        fprintf(f, "%u\t%s\t%u\t%u\t%.6f\n", i+1, t->word, t->gaps.n, t->posts.n,
                double(order.p[0]->gaps.n) / (i+1));
    }
    if (ferror(f) || fclose(f)) fail("frequency table write failed");
    order.clear();
}

// Decode every posting and position, not just the blocks a query touches.
void Index::scan() const {
    for (int group = 0; group < 3; ++group) {
        double start = now();
        U64 count = 0, bytes = 0, digest = 0;
        for (U32 i = 0; i < terms.n; ++i) {
            const Term &t = terms.p[i];
            if ((t.df <= 10 ? 0 : t.df <= 1000 ? 1 : 2) != group) continue;
            Reader d = t.docs, p = t.positions;
            bytes += (d.end - d.p) + (p.end - p.p);
            U32 id = 0;
            U64 seen = 0;
            for (U32 j = 0; j < t.df; ++j) {
                U32 gap = d.number(packed), tf = d.number(packed);
                if (!gap || gap > docs.n - id || !tf) fail("invalid posting");
                id += gap;
                U32 pos = 0;
                for (U32 k = 0; k < tf; ++k) {
                    U32 diff = p.number(packed);
                    if (!diff || diff > UINT32_MAX - pos) fail("invalid position");
                    pos += diff;
                    digest = digest * 1000003 + (U64(id) << 32) + pos + i;
                }
                seen += tf;
            }
            if (p.p != p.end || d.p != d.end || seen != t.cf) fail("frequency mismatch");
            count += seen;
        }
        printf("%d\t%lu\t%lu\t%016lx\t%.6f\n", group, count, bytes, digest, now() - start);
    }
}
