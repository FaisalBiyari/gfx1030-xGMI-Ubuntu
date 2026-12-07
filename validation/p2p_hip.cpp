// SPDX-License-Identifier: GPL-2.0-only
// Run as an unprivileged user on explicitly approved, idle GPUs.
#include <hip/hip_runtime.h>
#include "p2p_pattern.hpp"
#include <algorithm>
#include <chrono>
#include <cctype>
#include <memory>
#include <cstdlib>
#include <iomanip>
#include <iostream>
#include <regex>
#include <stdexcept>
#include <string>
#include <vector>

#define HIP(call) do { const auto status = (call); if (status != hipSuccess) \
    throw std::runtime_error(std::string(#call) + ": " + hipGetErrorString(status)); } while (0)

using word = std::uint32_t;
using clock_type = std::chrono::steady_clock;

__global__ void sm_write(word *dst, const word *src, std::size_t n) {
    for (std::size_t i = blockIdx.x * blockDim.x + threadIdx.x; i < n;
         i += std::size_t(gridDim.x) * blockDim.x)
        dst[i] = src[i];
}

struct Device {
    int ordinal;
    std::string bdf, arch;
};

static std::vector<Device> devices() {
    int count = 0;
    HIP(hipGetDeviceCount(&count));
    if (count < 1 || count > 64) throw std::runtime_error("unsupported device count");
    std::vector<Device> result;
    for (int i = 0; i < count; ++i) {
        char bdf[32] = {};
        hipDeviceProp_t prop{};
        HIP(hipDeviceGetPCIBusId(bdf, sizeof(bdf), i));
        HIP(hipGetDeviceProperties(&prop, i));
        std::string pci(bdf), arch(prop.gcnArchName);
        std::transform(pci.begin(), pci.end(), pci.begin(),
                       [](unsigned char ch) { return static_cast<char>(std::tolower(ch)); });
        arch = arch.substr(0, arch.find(':'));
        if (!std::regex_match(pci, std::regex("[0-9a-f]{4}:[0-9a-f]{2}:[0-9a-f]{2}\\.[0-7]")) ||
            !std::regex_match(arch, std::regex("gfx[0-9a-f]+")))
            throw std::runtime_error("unexpected HIP PCI identity or architecture");
        for (const auto &d : result)
            if (d.bdf == pci) throw std::runtime_error("duplicate HIP PCI identity");
        result.push_back({i, pci, arch});
    }
    return result;
}

static int resolve(const std::vector<Device> &ds, const std::string &bdf) {
    for (const auto &d : ds) if (d.bdf == bdf && d.arch == "gfx1030") return d.ordinal;
    throw std::runtime_error("requested gfx1030 BDF not found: " + bdf);
}

static void print_inventory(const std::vector<Device> &ds) {
    int runtime = 0, driver = 0;
    HIP(hipRuntimeGetVersion(&runtime));
    HIP(hipDriverGetVersion(&driver));
    std::cout << "{\"schema\":1,\"runtime\":" << runtime << ",\"driver\":" << driver << ",\"devices\":[";
    for (std::size_t i = 0; i < ds.size(); ++i) {
        const auto &d = ds[i];
        if (i) std::cout << ',';
        std::cout << "{\"ordinal\":" << d.ordinal << ",\"bdf\":\"" << d.bdf
                  << "\",\"arch\":\"" << d.arch << "\"}";
    }
    std::cout << "]}\n";
}

static unsigned parse_number(const char *s, unsigned low, unsigned high) {
    std::string value(s);
    if (value.empty() || value.size() > 10 || value.find_first_not_of("0123456789") != std::string::npos)
        throw std::runtime_error("invalid numeric argument");
    auto n = std::stoull(value);
    if (n < low || n > high) throw std::runtime_error("numeric argument out of bounds");
    return static_cast<unsigned>(n);
}

static void enable(int src, int dst) {
    int can = 0;
    HIP(hipDeviceCanAccessPeer(&can, src, dst));
    if (can != 1) throw std::runtime_error("HIP peer accessibility denied");
    HIP(hipSetDevice(src));
    // Fresh process per case: unexpected already-enabled state is an error.
    HIP(hipDeviceEnablePeerAccess(dst, 0));
}

static void device_allocation(word *pointer, int device) {
    hipPointerAttribute_t attributes{};
    HIP(hipPointerGetAttributes(&attributes, pointer));
    if (attributes.type != hipMemoryTypeDevice || attributes.device != device || attributes.isManaged)
        throw std::runtime_error("allocation is not non-managed device memory on the expected GPU");
}

struct Transfer {
    int src, dst, executor;
    std::size_t n, total;
    word *source = nullptr, *target = nullptr, *staging = nullptr;
    hipStream_t stream = nullptr;
    std::vector<word> host;

    Transfer(int a, int b, std::size_t words, const std::string &mode)
        : src(a), dst(b), executor(mode == "sm-read" ? b : a),
          n(words), total(words + 2 * p2p::guard_words), host(total) {
        HIP(hipSetDevice(src));
        HIP(hipMalloc(reinterpret_cast<void **>(&source), total * sizeof(word)));
        device_allocation(source, src);
        HIP(hipSetDevice(dst));
        HIP(hipMalloc(reinterpret_cast<void **>(&target), total * sizeof(word)));
        device_allocation(target, dst);
        HIP(hipSetDevice(executor));
        HIP(hipStreamCreateWithFlags(&stream, hipStreamNonBlocking));
        if (mode == "staged") HIP(hipHostMalloc(reinterpret_cast<void **>(&staging), n * sizeof(word), hipHostMallocDefault));
    }

    void initialize(word seed) {
        for (std::size_t i = 0; i < total; ++i) host[i] = p2p::expected(i, n, seed, true, false);
        HIP(hipSetDevice(src));
        HIP(hipMemcpy(source, host.data(), total * sizeof(word), hipMemcpyHostToDevice));
        HIP(hipDeviceSynchronize());
        for (std::size_t i = 0; i < total; ++i) host[i] = p2p::expected(i, n, seed, false, false);
        HIP(hipSetDevice(dst));
        HIP(hipMemcpy(target, host.data(), total * sizeof(word), hipMemcpyHostToDevice));
        HIP(hipDeviceSynchronize());
    }

    void submit(const std::string &mode) {
        HIP(hipSetDevice(executor));
        const auto *s = source + p2p::guard_words;
        auto *d = target + p2p::guard_words;
        if (mode == "sm-write" || mode == "sm-read") {
            const auto blocks = static_cast<unsigned>(std::min<std::size_t>((n + 255) / 256, 4096));
            hipLaunchKernelGGL(sm_write, dim3(blocks), dim3(256), 0, stream, d, s, n);
            HIP(hipGetLastError());
        } else if (mode == "copy" || mode == "copy-nosdma") {
            // A peer copy requests the runtime copy path; engine and physical
            // routing must be independently traced, never inferred from timing.
            HIP(hipMemcpyPeerAsync(d, dst, s, src, n * sizeof(word), stream));
        } else {
            HIP(hipMemcpy(staging, s, n * sizeof(word), hipMemcpyDeviceToHost));
            HIP(hipSetDevice(dst));
            HIP(hipMemcpy(d, staging, n * sizeof(word), hipMemcpyHostToDevice));
        }
    }

    void synchronize() {
        HIP(hipSetDevice(executor));
        HIP(hipStreamSynchronize(stream));
        HIP(hipSetDevice(src));
        HIP(hipDeviceSynchronize());
        HIP(hipSetDevice(dst));
        HIP(hipDeviceSynchronize());
    }

    void check(word seed, bool is_source, bool copied) {
        HIP(hipSetDevice(is_source ? src : dst));
        HIP(hipMemcpy(host.data(), is_source ? source : target,
                      total * sizeof(word), hipMemcpyDeviceToHost));
        HIP(hipDeviceSynchronize());
        for (std::size_t i = 0; i < total; ++i) {
            const auto expected = p2p::expected(i, n, seed, is_source, copied);
            if (host[i] != expected)
                throw std::runtime_error(std::string(is_source ? "source" : "destination") +
                    " corruption at word " + std::to_string(i) +
                    " expected=" + std::to_string(expected) + " actual=" + std::to_string(host[i]));
        }
    }

    void release() {
        HIP(hipSetDevice(executor));
        HIP(hipStreamDestroy(stream));
        HIP(hipSetDevice(src));
        HIP(hipFree(source));
        HIP(hipSetDevice(dst));
        HIP(hipFree(target));
        if (staging) HIP(hipHostFree(staging));
    }
};

int main(int argc, char **argv) {
    try {
        if (argc == 2 && std::string(argv[1]) == "--list") {
            print_inventory(devices());
            return 0;
        }
        if (argc != 7) throw std::runtime_error("usage: p2p-hip --list | SRC_BDF DST_BDF sm-write|sm-read|copy|copy-nosdma|staged WORDS ITERATIONS uni|bi");
        const std::string a(argv[1]), b(argv[2]), mode(argv[3]), direction(argv[6]);
        const auto n = parse_number(argv[4], 1, 16 * 1024 * 1024);
        const auto repeats = parse_number(argv[5], 1, 128);
        const bool bi = direction == "bi";
        if (a == b || (mode != "sm-write" && mode != "sm-read" && mode != "copy" && mode != "copy-nosdma" && mode != "staged") ||
            (!bi && direction != "uni") || (bi && mode == "staged"))
            throw std::runtime_error("invalid pair, mode or direction");
        if (mode == "copy" || mode == "copy-nosdma") {
            const char *sdma = std::getenv("HSA_ENABLE_SDMA");
            const char *peer = std::getenv("HSA_ENABLE_PEER_SDMA");
            if (!sdma || std::string(sdma) != "1" || !peer ||
                std::string(peer) != (mode == "copy" ? "1" : "0"))
                throw std::runtime_error("copy mode does not match requested runtime environment");
        }
        const auto ds = devices();
        const int src = resolve(ds, a), dst = resolve(ds, b);
        if (mode != "staged") {
            if (mode == "sm-read") enable(dst, src);
            else enable(src, dst);
            if (bi) {
                if (mode == "sm-read") enable(src, dst);
                else enable(dst, src);
            }
        }
        Transfer forward(src, dst, n, mode);
        // Separate source/target allocations for simultaneous opposite directions.
        std::unique_ptr<Transfer> reverse;
        if (bi) reverse.reset(new Transfer(dst, src, n, mode));
        double seconds = 0.0;
        for (unsigned i = 0; i < repeats; ++i) {
            const word seed = 0x13579bdfU + i * 0x9e3779b9U;
            const word other = seed ^ 0xa5a55a5aU;
            forward.initialize(seed);
            if (reverse) reverse->initialize(other);
            forward.check(seed, true, false);
            forward.check(seed, false, false);
            if (reverse) {
                reverse->check(other, true, false);
                reverse->check(other, false, false);
            }
            const auto begin = clock_type::now();
            forward.submit(mode);
            if (reverse) reverse->submit(mode);
            forward.synchronize();
            if (reverse) reverse->synchronize();
            seconds += std::chrono::duration<double>(clock_type::now() - begin).count();
            forward.check(seed, true, true);
            forward.check(seed, false, true);
            if (reverse) {
                reverse->check(other, true, true);
                reverse->check(other, false, true);
            }
        }
        forward.release();
        if (reverse) reverse->release();
        if (!(seconds > 0)) throw std::runtime_error("invalid timing");
        std::cout << std::setprecision(17)
                  << "{\"schema\":1,\"src\":\"" << a << "\",\"dst\":\"" << b
                  << "\",\"mode\":\"" << mode << "\",\"direction\":\"" << direction
                  << "\",\"words\":" << n << ",\"iterations\":" << repeats
                  << ",\"checked_words\":" << std::uint64_t(n + 2 * p2p::guard_words) * repeats * (bi ? 8 : 4)
                  << ",\"seconds\":" << seconds << ",\"status\":\"PASS\"}\n";
        return 0;
    } catch (const std::exception &e) {
        std::cerr << "P2P worker failure: " << e.what() << '\n';
        // No device reset, global policy changes or success on partial results.
        return 1;
    }
}
