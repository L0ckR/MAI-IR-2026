// These tests also run in Release builds, where CMake defines NDEBUG.
#ifdef NDEBUG
#undef NDEBUG
#endif
#include <cassert>
#include "text.h"
#include <stdio.h>
#include <string.h>

static void test_tokenization() {
    const char *cursor = " \tЁЖ, ёлка. Ая 5G wi-fi don't 🇷🇺 Я123A!\n";
    char token[128];
    const char *tokens[] = {"еж", "елка", "ая", "5g", "wi", "fi", "don", "t", "я123a"};
    for (const char *expected : tokens) {
        bool found = next_token(cursor, token, sizeof token);
        if (!found || strcmp(token, expected) != 0)
            fprintf(stderr, "Expected token '%s', got '%s'\n", expected, found ? token : "<end>");
        assert(found && strcmp(token, expected) == 0);
        printf("[OK] %s\n", token);
    }
    bool found = next_token(cursor, token, sizeof token);
    assert(!found && !*cursor);
    puts("[OK] end of input");

    cursor = "\xd0:\xf0\x80\x80\x80😀\xd1";
    found = next_token(cursor, token, sizeof token);
    assert(!found && !*cursor);
    puts("[OK] skip invalid UTF-8 and emoji");

    cursor = "ББа3 я A B c";
    found = next_token(cursor, token, 4);
    assert(found && strcmp(token, "б") == 0);
    puts("[OK] truncate at a full UTF-8 character");
    found = next_token(cursor, token, 3);
    assert(found && strcmp(token, "я") == 0);
    puts("[OK] discard overflow, exact fit");
    found = next_token(cursor, token, 1);
    assert(found && token[0] == 0);
    puts("[OK] only room for NUL");
    found = next_token(cursor, nullptr, 0);
    assert(found);
    puts("[OK] skip without writing");
    found = next_token(cursor, token, 2);
    assert(found && strcmp(token, "c") == 0 && !*cursor);
    puts("[OK] last word without delimiter");
}

static void expect_stem(const char *token, const char *expected) {
    char word[128];
    snprintf(word, sizeof word, "%s", token);
    stem(word);
    if (strcmp(word, expected) != 0)
        fprintf(stderr, "stem('%s'): expected '%s', got '%s'\n", token, expected, word);
    assert(strcmp(word, expected) == 0);
    printf("[OK] stem(%s) = %s\n", token, *word ? word : "<empty>");
}

static void test_stemming() {
    expect_stem("кошка", "кошк");
    expect_stem("кошками", "кошк");
    expect_stem("машины", "машин");
    expect_stem("машинами", "машин");
    expect_stem("поиска", "поиск");
    expect_stem("поиском", "поиск");
    expect_stem("поисковыми", "поисков");
    expect_stem("институт", "институт");
    expect_stem("самолеты", "самолет");
    expect_stem("самолет", "самолет");
    expect_stem("статья", "стать");
    expect_stem("статьями", "стать");
    expect_stem("учиться", "уч");
    expect_stem("в", "в");
    expect_stem("маи2026", "маи2026");
    expect_stem("networks", "network");
    expect_stem("network", "network");
    expect_stem("galaxies", "galaxi");
    expect_stem("galaxy", "galaxi");
    expect_stem("particles", "particle");
    expect_stem("particle", "particle");
    expect_stem("studies", "studi");
    expect_stem("study", "studi");
    expect_stem("runs", "run");
    expect_stem("running", "run");
    expect_stem("searching", "search");
    expect_stem("searches", "search");
    expect_stem("making", "make");
    expect_stem("analysis", "analysis");
    expect_stem("class", "class");
    expect_stem("123", "123");
    expect_stem("web2sites", "web2sites");
    expect_stem("переводwords", "переводwords");
    expect_stem("", "");
}

int main(int argc, char **argv) {
    if (argc == 1) {
        test_tokenization();
        test_stemming();
    } else if (argc == 2 && !strcmp(argv[1], "tokenization")) {
        test_tokenization();
    } else if (argc == 2 && !strcmp(argv[1], "stemming")) {
        test_stemming();
    } else {
        fprintf(stderr, "Usage: %s [tokenization|stemming]\n", argv[0]);
        return 2;
    }
    return 0;
}
