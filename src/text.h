#pragma once

#include <stddef.h>

// Reads one run of Latin/Russian letters and ASCII digits. The cursor stops
// at the separator. A short buffer receives only a whole-code-point prefix,
// but the cursor still advances past the entire run. Capacity includes NUL.
bool next_token(const char *&cursor, char *out, size_t capacity);

// In-place suffix reduction for a normalized token. Mixed words are unchanged.
void stem(char *word);
