// SPDX-License-Identifier: GPL-2.0-only
// Host-only pattern regression. No HIP or GPU requirements.
#include "../validation/p2p_pattern.hpp"
#include <cassert>
#include <vector>

int main() {
    constexpr std::size_t n = 1025;
    constexpr std::uint32_t seed = 0x13579bdfU;
    constexpr auto total = n + 2 * p2p::guard_words;
    std::vector<std::uint32_t> src(total), dst(total);
    for (std::size_t i = 0; i < total; ++i) {
        src[i] = p2p::expected(i, n, seed, true, false);
        dst[i] = p2p::expected(i, n, seed, false, false);
        if (i >= p2p::guard_words && i < n + p2p::guard_words) {
            assert(src[i] == ~dst[i]);
            assert(src[i] != p2p::expected(i, n, seed + 1, true, false));
            dst[i] = src[i];
        } else {
            assert(src[i] != dst[i]);
        }
    }
    for (std::size_t i = 0; i < total; ++i) {
        assert(src[i] == p2p::expected(i, n, seed, true, true));
        assert(dst[i] == p2p::expected(i, n, seed, false, true));
    }
    assert(p2p::pattern(0, 0) == 0);
    assert(p2p::pattern(1, 0) == 0x688990c0U);
}
