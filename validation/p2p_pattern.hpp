// SPDX-License-Identifier: GPL-2.0-only
// Deterministic nonconstant payload and independent guard values.
// Unsigned arithmetic is intentional and defined modulo 2^32.
#pragma once
#include <cstddef>
#include <cstdint>

namespace p2p {
constexpr std::size_t guard_words = 64;
inline std::uint32_t pattern(std::size_t i, std::uint32_t seed) {
    std::uint32_t x = static_cast<std::uint32_t>(i) ^ seed;
    x ^= x >> 16;
    x *= 0x7feb352dU;
    x ^= x >> 15;
    x *= 0x846ca68bU;
    return x ^ (x >> 16);
}
inline std::uint32_t expected(std::size_t i, std::size_t words,
                              std::uint32_t seed, bool source, bool copied) {
    if (i < guard_words || i >= guard_words + words)
        return pattern(i, seed ^ (source ? 0x746a851bU : 0xa531e429U));
    auto value = pattern(i - guard_words, seed);
    return source || copied ? value : ~value;
}
}
