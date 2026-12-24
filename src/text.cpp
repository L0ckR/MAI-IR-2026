#include "text.h"
#include <string.h>

// Only the two Cyrillic leading bytes used by the Russian alphabet need
// decoding. Every other non-ASCII byte is treated as a separator.
static unsigned letter(const char *s) {
    unsigned c = (unsigned char)s[0];
    if (c >= 'A' && c <= 'Z') return c + ('a' - 'A');
    if ((c >= 'a' && c <= 'z') || (c >= '0' && c <= '9')) return c;
    if (c != 0xd0 && c != 0xd1) return 0;
    unsigned trail = (unsigned char)s[1];
    if ((trail & 0xc0) != 0x80) return 0;
    c = ((c & 31) << 6) | (trail & 63);
    if (c == U'Ё' || c == U'ё') return U'е';
    if (c >= U'А' && c <= U'Я') return c + (U'а' - U'А');
    return c >= U'а' && c <= U'я' ? c : 0;
}

bool next_token(const char *&cursor, char *out, size_t capacity) {
    size_t written = 0;
    unsigned c;
    while (*cursor && !letter(cursor)) ++cursor;
    bool found = *cursor != 0;
    bool full = false;
    while ((c = letter(cursor))) {
        size_t width = c < 128 ? 1 : 2;
        if (written + width >= capacity) full = true;
        if (!full) {
            if (width == 1) out[written++] = (char)c;
            else {
                out[written++] = (char)(0xc0 | (c >> 6));
                out[written++] = (char)(0x80 | (c & 63));
            }
        }
        cursor += width;
    }
    if (capacity) out[written] = 0;
    return found;
}

static bool ends(const char *word, size_t n, const char *suffix) {
    size_t k = strlen(suffix);
    return n >= k && memcmp(word + n - k, suffix, k) == 0;
}

// Only suffixes after the first vowel may be removed. Keep at least two
// letters so that short words such as "ель" do not lose an entire root.
static void russian(char *word) {
    size_t n = 0, first_vowel_end = 0;
    while (word[n]) {
        unsigned c = letter(word + n);
        if (c < U'а' || c > U'я') return;
        n += 2;
        if (!first_vowel_end) {
            switch (c) {
                case U'а': case U'е': case U'и': case U'о': case U'у':
                case U'ы': case U'э': case U'ю': case U'я': first_vowel_end = n;
            }
        }
    }
    if (!first_vowel_end || n < 6) return;
    size_t keep = first_vowel_end > 4 ? first_vowel_end : 4;
    if (n >= keep + 4 && (ends(word, n, "ся") || ends(word, n, "сь"))) n -= 4;
    // Longer endings take precedence over their own final vowels.
    static const char *const endings[] = {
        "иями", "овать", "евать",
        "ами", "ями", "иях", "ием", "иям", "ого", "его", "ому", "ему", "ыми", "ими",
        "ать", "ять", "ить", "еть", "ала", "или", "али", "ает", "ают", "яет", "яют",
        "ов", "ев", "ей", "ам", "ям", "ах", "ях", "ом", "ем", "ым", "им", "ой", "ий",
        "ый", "ая", "яя", "ую", "юю", "ое", "ее", "ые", "ие", "ия", "ию", "ии",
        "ых", "их",
        "а", "я", "ы", "и", "о", "у", "ю", "е", "ь"
    };
    for (const char *suffix : endings) {
        size_t k = strlen(suffix);
        if (n >= keep + k && memcmp(word + n - k, suffix, k) == 0) {
            n -= k;
            break;
        }
    }
    word[n] = 0;
}

static bool vowel(char c) {
    return strchr("aeiouy", c) != nullptr;
}

static void english(char *word) {
    size_t n = 0;
    while (word[n]) {
        if (word[n] < 'a' || word[n] > 'z') return;
        ++n;
    }
    if (n < 4) return;
    if (n >= 5 && (ends(word, n, "ies") || ends(word, n, "ied"))) n -= 2;
    else if (ends(word, n, "sses") || ends(word, n, "ches") || ends(word, n, "shes")
             || ends(word, n, "xes") || ends(word, n, "zes")) n -= 2;
    else if (word[n-1] == 's' && !strchr("siu", word[n-2])) --n;
    else {
        size_t k = ends(word, n, "ing") ? 3 : ends(word, n, "ed") ? 2 : 0;
        if (k && n - k >= 3 && strcspn(word, "aeiouy") < n - k) {
            n -= k;
            if (word[n-1] == word[n-2] && strchr("bdgmnprt", word[n-1])) --n;
            else if (n == 3 && !vowel(word[0]) && vowel(word[1])
                     && !vowel(word[2]) && !strchr("wx", word[2])) word[n++] = 'e';
        }
    }
    if (word[n-1] == 'y' && !vowel(word[n-2])) word[n-1] = 'i';
    word[n] = 0;
}

void stem(char *word) {
    if ((unsigned char)word[0] < 128) english(word);
    else russian(word);
}
