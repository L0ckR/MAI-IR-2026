#include "index.h"
#include "text.h"
#include <errno.h>
#include <sys/stat.h>

static void check_paths(const char *input, const char *out, const char *raw, const char *freq) {
    const char *paths[] = {input, out, raw, freq};
    struct stat status[4]{};
    bool exists[4]{};
    for (int i = 0; i < 4; ++i) {
        if (!paths[i] || (i == 0 && !strcmp(paths[i], "-"))) continue;
        exists[i] = stat(paths[i], &status[i]) == 0;
        for (int j = 0; j < i; ++j) {
            if (!paths[j]) continue;
            if (!strcmp(paths[i], paths[j]) ||
                (exists[i] && exists[j] && status[i].st_dev == status[j].st_dev &&
                 status[i].st_ino == status[j].st_ino))
                fail("input and output files must be distinct");
        }
    }
}

static U32 length(const char *s) {
    U32 n = 0;
    for (; *s; ++s) n += (Byte(*s) & 0xc0) != 0x80;
    return n;
}

static void read_corpus(const char *input, Index *idx, bool print, bool stemming, U32 limit) {
    FILE *f = !strcmp(input, "-") ? stdin : open_file(input, "r");
    char *line = nullptr;
    size_t capacity = 0;
    U32 nd = 0;
    U64 bytes = 0, characters = 0, count = 0, body_bytes = 0;
    double start = now();
    ssize_t len;
    while (nd < limit && (len = getline(&line, &capacity, f)) >= 0) {
        if (len && line[len-1] == '\n') --len;
        if (len && line[len-1] == '\r') --len;
        line[len] = 0;
        if (memchr(line, 0, len) || memchr(line, '\r', len)) fail("invalid TSV control character");
        char *title = strchr(line, '\t');
        char *body = title ? strchr(title + 1, '\t') : nullptr;
        if (!title || !body || title == line || body == title + 1)
            fail("expected URL<TAB>title<TAB>text");
        *title++ = 0;
        *body++ = 0;
        if (strchr(body, '\t')) fail("unexpected field in document");
        if (idx) {
            Doc doc{strdup(line), strdup(title)};
            if (!doc.url || !doc.title) fail("out of memory");
            idx->docs.append(doc);
        }
        ++nd;
        body_bytes += strlen(body);
        bytes += strlen(title) + strlen(body);
        U32 pos = 0;
        const char *fields[] = {title, body};
        for (const char *field : fields) {
            const char *cursor = field;
            char word[WORD];
            while (next_token(cursor, word, WORD)) {
                characters += length(word);
                if (stemming) stem(word);
                if (print) printf("%s\n", word);
                if (++pos == 0) fail("document too long");
                if (!idx) continue;
                Term &t = *idx->lookup(word, true);
                if (!t.posts.n || t.posts.p[t.posts.n-1].id != nd) {
                    t.posts.append({nd, 0});
                    t.last_position = 0;
                }
                ++t.posts.p[t.posts.n-1].tf;
                t.gaps.append(pos - t.last_position);
                t.last_position = pos;
            }
        }
        count += pos;
    }
    if (ferror(f)) fail("corpus read error");
    free(line);
    if (f != stdin) fclose(f);
    if (!nd) fail("empty corpus");
    if (!print)
        printf("documents=%u bytes=%lu body_bytes=%lu tokens=%lu avg_length=%.6f read_s=%.6f\n",
               nd, bytes, body_bytes, count, count ? double(characters) / count : 0, now() - start);
}

void build(const char *input, const char *out, const char *raw, const char *freq, bool stemming) {
    check_paths(input, out, raw, freq);
    Index index;
    index.stemming = stemming;
    read_corpus(input, &index, false, stemming, UINT32_MAX);
    U64 letters = 0, pairs = 0;
    for (U32 i = 0; i < index.terms.n; ++i) {
        letters += length(index.terms.p[i].word);
        pairs += index.terms.p[i].posts.n;
    }
    printf("terms=%u avg_term=%.6f pairs=%lu\n", index.terms.n,
           index.terms.n ? double(letters) / index.terms.n : 0, pairs);
    index.save(out, true);
    if (raw) index.save(raw, false);
    if (freq) index.zipf(freq);
}

static U32 parse_uint(const char *s) {
    char *end;
    errno = 0;
    unsigned long n = strtoul(s, &end, 10);
    if (!*s || *s == '-' || *end || errno || n > UINT32_MAX) fail("bad number");
    return n;
}

int main(int argc, char **argv) {
    if (argc < 3) fail("build TSV INDEX [--raw FILE] [--zipf FILE] [--no-stem]\n"
                       "    tokens TSV [--print] [--stem] [--limit N]\n"
                       "    search INDEX [--boolean] [--offset N] [--limit N] [--interactive]\n"
                       "    scan INDEX");
    const char *cmd = argv[1];
    if (!strcmp(cmd, "build")) {
        if (argc < 4) fail("missing output index");
        const char *raw = nullptr, *freq = nullptr;
        bool stemming = true;
        for (int i = 4; i < argc; ++i) {
            if (!strcmp(argv[i], "--no-stem")) stemming = false;
            else if (!strcmp(argv[i], "--raw") && i+1 < argc) raw = argv[++i];
            else if (!strcmp(argv[i], "--zipf") && i+1 < argc) freq = argv[++i];
            else fail("unknown build option");
        }
        build(argv[2], argv[3], raw, freq, stemming);
    } else if (!strcmp(cmd, "tokens")) {
        bool print = false, stemming = false;
        U32 limit = UINT32_MAX;
        for (int i = 3; i < argc; ++i) {
            if (!strcmp(argv[i], "--print")) print = true;
            else if (!strcmp(argv[i], "--stem")) stemming = true;
            else if (!strcmp(argv[i], "--limit") && i+1 < argc) limit = parse_uint(argv[++i]);
            else fail("unknown tokens option");
        }
        read_corpus(argv[2], nullptr, print, stemming, limit);
    } else if (!strcmp(cmd, "scan") && argc == 3) {
        Index index;
        index.load(argv[2]);
        index.scan();
    } else if (!strcmp(cmd, "search")) {
        bool boolean = false, interactive = false;
        U32 limit = 50, offset = 0;
        for (int i = 3; i < argc; ++i) {
            if (!strcmp(argv[i], "--boolean")) boolean = true;
            else if (!strcmp(argv[i], "--interactive")) interactive = true;
            else if (!strcmp(argv[i], "--offset") && i+1 < argc) offset = parse_uint(argv[++i]);
            else if (!strcmp(argv[i], "--limit") && i+1 < argc) limit = parse_uint(argv[++i]);
            else fail("unknown search option");
        }
        Index index;
        index.load(argv[2]);
        search(index, boolean, interactive, offset, limit);
    } else fail("invalid command");
}
