#include "text.h"
#include <stdio.h>
#include <string.h>

static int failures;

static void check(bool passed, const char *label) {
    printf("[%s] %s\n", passed ? "OK" : "FAIL", label);
    if (!passed) ++failures;
}

static void expect_stem(const char *token, const char *expected) {
    char word[128];
    snprintf(word, sizeof word, "%s", token);
    stem(word);
    bool ok = strcmp(word, expected) == 0;
    printf("[%s] stem(%s) = %s", ok ? "OK" : "FAIL", token, word);
    if (!ok) {
        ++failures;
        printf(" (expected %s)", expected);
    }
    putchar('\n');
}

int main() {
    const char *cursor = " \tЁЖ, ёлка. Ая 5G wi-fi don't 🇷🇺 Я123A!\n";
    char token[128];
    const char *tokens[] = {"еж", "елка", "ая", "5g", "wi", "fi", "don", "t", "я123a"};
    for (const char *expected : tokens) {
        check(next_token(cursor, token, sizeof token) && !strcmp(token, expected), expected);
    }
    check(!next_token(cursor, token, sizeof token) && *cursor == 0, "end of input");
    cursor = "\xd0:\xf0\x80\x80\x80😀\xd1";
    check(!next_token(cursor, token, sizeof token) && !*cursor, "skip invalid UTF-8 and emoji");
    cursor = "ББа3 я A B c";
    check(next_token(cursor, token, 4) && !strcmp(token, "б"), "truncate at a full UTF-8 character");
    check(next_token(cursor, token, 3) && !strcmp(token, "я"), "discard overflow, exact fit");
    check(next_token(cursor, token, 1) && token[0] == 0, "only room for NUL");
    check(next_token(cursor, nullptr, 0), "skip without writing");
    check(next_token(cursor, token, 2) && !strcmp(token, "c") && !*cursor, "last word without delimiter");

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
    return failures != 0;
}
