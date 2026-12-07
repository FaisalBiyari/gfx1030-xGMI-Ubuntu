// SPDX-License-Identifier: GPL-2.0-only
// CPU oracle for exact small integer-valued collective payloads.
#pragma once
#include <cstddef>
#include <cstdint>
#include <stdexcept>
#include <string>

namespace collective {
constexpr std::size_t guard = 64;
inline int input(unsigned rank, std::size_t index, unsigned iteration, unsigned epoch) {
    // Rank-specific fingerprints over the payload; exact even in BF16.
    // At most 16 ranks and |input| <= 8, so every partial sum is exact.
    std::uint32_t x = static_cast<std::uint32_t>(index) ^ (rank * 0x9e3779b9U) ^
        (iteration * 0x85ebca6bU) ^ (epoch * 0xc2b2ae35U);
    x ^= x >> 16;
    x *= 0x7feb352dU;
    x ^= x >> 15;
    x *= 0x846ca68bU;
    x ^= x >> 16;
    return static_cast<int>(x % 17U) - 8;
}
inline int sum(unsigned ranks, std::size_t index, unsigned iteration, unsigned epoch) {
    int result = 0;
    for (unsigned r = 0; r < ranks; ++r) result += input(r, index, iteration, epoch);
    return result;
}
constexpr unsigned gemm_cols = 32, gemm_inner = 16;
inline int matrix_a(unsigned rank, std::size_t row, unsigned k, unsigned it, unsigned ep) {
    return input(rank, row * gemm_inner + k, it, ep) % 3;
}
inline int matrix_b(unsigned rank, unsigned k, unsigned col, unsigned it, unsigned ep) {
    return input(rank, k * gemm_cols + col, it ^ 0x55U, ep) % 3;
}
inline int partial(unsigned rank, std::size_t index, unsigned it, unsigned ep) {
    int value = 0;
    for (unsigned k=0;k<gemm_inner;++k)
        value += matrix_a(rank,index/gemm_cols,k,it,ep) *
                 matrix_b(rank,k,index%gemm_cols,it,ep);
    return value;
}
inline std::size_t send_count(const std::string &op, std::size_t n, unsigned ranks) {
    return op == "reduce-scatter" ? n * ranks : n;
}
inline std::size_t recv_count(const std::string &op, std::size_t n, unsigned ranks) {
    return op == "all-gather" ? n * ranks : n;
}
inline int output(const std::string &op, unsigned rank, unsigned ranks,
                  std::size_t i, std::size_t n, unsigned iteration, unsigned epoch) {
    if (op == "all-reduce") return sum(ranks, i, iteration, epoch);
    if (op == "sharded-gemm") {
        int value=0;
        for (unsigned r=0;r<ranks;++r) value+=partial(r,i,iteration,epoch);
        return value;
    }
    if (op == "all-gather") return input(static_cast<unsigned>(i / n), i % n, iteration, epoch);
    if (op == "reduce-scatter") return sum(ranks, rank * n + i, iteration, epoch);
    if (op == "broadcast") return input((iteration + epoch) % ranks, i, iteration, epoch);
    throw std::invalid_argument("unknown collective");
}
inline int guard_value(unsigned rank, std::size_t i, bool source, unsigned iteration, unsigned epoch) {
    return -(source ? 64 : 128) - static_cast<int>((rank * 7 + i % guard +
             iteration * 3 + epoch * 7) % 32);
}
constexpr int poison = -256;
}
