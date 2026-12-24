#include "index.h"
#include "text.h"
#include <math.h>

enum Op { WORD_OP, AND, OR, NOT, LEFT, RIGHT, END };
struct Node {
    Op op;
    int a, b;
    Term *term;
};

// Grammar: disjunction -> conjunction ('||' conjunction)*.
// Conjunction also accepts adjacent operands. Without explicit operators
// a ranked query substitutes OR for this implicit AND.
struct Parser {
    Index &idx;
    const char *s;
    bool soft;
    Node nodes[256]{};
    int used = 0;
    Op op = END;
    char word[WORD]{};

    void advance() {
        while (*s) {
            switch (*s) {
            case '(': ++s; op = LEFT; return;
            case ')': ++s; op = RIGHT; return;
            case '!': ++s; op = NOT; return;
            case '&': case '|':
                if (s[1] != *s) throw "Ожидается && или ||";
                op = *s == '&' ? AND : OR; s += 2; return;
            default: break;
            }
            // Tokenize only text up to the nearest operator.
            size_t len = strcspn(s, "()!&|");
            char part[4097];
            memcpy(part, s, len);
            part[len] = 0;
            const char *p = part;
            bool found = next_token(p, word, WORD);
            s += p - part;
            if (found) {
                if (idx.stemming) stem(word);
                op = WORD_OP;
                return;
            }
        }
        op = END;
    }

    int add(Op kind, int a = -1, int b = -1, Term *term = nullptr) {
        if (used >= 256) throw "Слишком много операций";
        nodes[used] = {kind, a, b, term};
        return used++;
    }

    int atom(int depth) {
        if (depth > 48) throw "Слишком глубокая вложенность";
        if (op == NOT) { advance(); return add(NOT, atom(depth + 1)); }
        if (op == LEFT) {
            advance();
            int root = disjunction(depth + 1);
            if (op != RIGHT) throw "Нет закрывающей скобки";
            advance();
            return root;
        }
        if (op != WORD_OP) throw "Ожидается слово";
        int node = add(WORD_OP, -1, -1, idx.lookup(word));
        advance();
        return node;
    }

    int conjunction(int depth) {
        int left = atom(depth);
        while (op == AND || op == LEFT || op == NOT || op == WORD_OP) {
            if (op == AND) advance();
            left = add(soft ? OR : AND, left, atom(depth));
        }
        return left;
    }

    int disjunction(int depth) {
        int left = conjunction(depth);
        while (op == OR) { advance(); left = add(OR, left, conjunction(depth)); }
        return left;
    }

    int parse() {
        if (strlen(s) > 4096) throw "Слишком длинный запрос";
        advance();
        int root = disjunction(0);
        if (op != END) throw "Лишняя закрывающая скобка";
        return root;
    }

    // Push negation down to leaves. Negative filters add no score.
    // -1 marks a non-match; matching by negation alone scores zero.
    double *evaluate(int id, bool negated, bool rank) const {
        const Node &node = nodes[id];
        U32 n = idx.docs.n;
        if (node.op == NOT) return evaluate(node.a, !negated, rank);
        if (node.op == WORD_OP) {
            double *scores = new double[n];
            for (U32 i = 0; i < n; ++i) scores[i] = negated ? 0 : -1;
            if (node.term) {
                const Term &t = *node.term;
                Reader r = t.docs;
                double idf = 1 + log((n + 1.0) / (t.df + 1.0));
                U32 doc = 0;
                for (U32 i = 0; i < t.df; ++i) {
                    U32 diff = r.number(idx.packed), tf = r.number(idx.packed);
                    if (!diff || diff > n - doc || !tf) fail("bad posting");
                    doc += diff;
                    scores[doc-1] = negated ? -1 : rank ? (1 + log(tf)) * idf : 0;
                }
                if (r.p != r.end) fail("bad postings length");
            }
            return scores;
        }
        double *a = evaluate(node.a, negated, rank);
        double *b = evaluate(node.b, negated, rank);
        bool require_both = (node.op == AND) != negated;
        for (U32 i = 0; i < n; ++i) {
            if (a[i] >= 0 && b[i] >= 0) a[i] += b[i];
            else if (require_both) a[i] = -1;
            else if (a[i] < 0) a[i] = b[i];
        }
        delete[] b;
        return a;
    }
};

struct Hit { U32 id; double score; };

static void query(Index &idx, const char *s, bool boolean, U32 offset, U32 limit) {
    double start = now();
    Parser parser{idx, s, !boolean && !strpbrk(s, "()!&|")};
    int root = parser.parse();
    double *scores = parser.evaluate(root, false, !boolean);
    Array<Hit> hits{};
    for (U32 i = 0; i < idx.docs.n; ++i)
        if (scores[i] >= 0) hits.append({i, scores[i]});
    delete[] scores;
    if (!boolean) {
        sort_items(hits.p, hits.n, [](Hit a, Hit b) {
            return a.score != b.score ? a.score > b.score : a.id < b.id;
        });
    }
    printf("OK\t%u\t%.0f\n", hits.n, (now() - start) * 1e6);
    for (U32 i = offset; i < hits.n && i - offset < limit; ++i) {
        Hit h = hits.p[i];
        const Doc &d = idx.docs.p[h.id];
        printf("%u\t%.9f\t%s\t%s\n", h.id + 1, h.score, d.title, d.url);
    }
    hits.clear();
}

void search(Index &index, bool boolean, bool interactive, U32 offset, U32 limit) {
    char *line = nullptr;
    size_t cap = 0;
    while (getline(&line, &cap, stdin) >= 0) {
        line[strcspn(line, "\r\n")] = 0;
        char *s = line;
        try {
            if (interactive) {
                char *next;
                unsigned long off = strtoul(s, &next, 10);
                if (next == s || off > UINT32_MAX || *next != '\t' ||
                    (next[1] != 'b' && next[1] != 'r') || next[2] != '\t')
                    throw "Неверные параметры запроса";
                offset = off;
                boolean = next[1] == 'b';
                s = next + 3;
            }
            query(index, s, boolean, offset, limit);
        } catch (const char *error) {
            printf("ERROR\t%s\n", error);
        }
        putchar('\n');
        fflush(stdout);
    }
    free(line);
}
