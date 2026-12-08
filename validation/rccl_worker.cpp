// SPDX-License-Identifier: GPL-2.0-only
// Single-process, multi-GPU RCCL correctness worker; no network listener.
#include <hip/hip_runtime.h>
#include <hip/hip_fp16.h>
#include <hip/hip_bfloat16.h>
#if __has_include(<rccl/rccl.h>)
#include <rccl/rccl.h>
#else
#include <nccl.h>
#endif
#include "collective_oracle.hpp"
#include <algorithm>
#include <chrono>
#include <cctype>
#include <cstdint>
#include <iomanip>
#include <iostream>
#include <regex>
#include <stdexcept>
#include <string>
#include <vector>

#define HIP(call) do { const auto hip_status_ = (call); if (hip_status_ != hipSuccess) \
    throw std::runtime_error(std::string(#call) + ": " + hipGetErrorString(hip_status_)); } while (0)
#define NCCL(call) do { const auto nccl_status_ = (call); if (nccl_status_ != ncclSuccess) \
    throw std::runtime_error(std::string(#call) + ": " + ncclGetErrorString(nccl_status_)); } while (0)

static unsigned number(const char *s, unsigned lo, unsigned hi) {
    std::string v(s);
    if (v.empty() || v.size() > 10 || v.find_first_not_of("0123456789") != std::string::npos)
        throw std::runtime_error("invalid integer");
    auto n = std::stoull(v);
    if (n < lo || n > hi) throw std::runtime_error("integer outside bounds");
    return static_cast<unsigned>(n);
}
struct Device { int ordinal; std::string bdf, arch; };
static std::vector<Device> inventory() {
    int n = 0;
    HIP(hipGetDeviceCount(&n));
    if (n < 1 || n > 64) throw std::runtime_error("invalid GPU count");
    std::vector<Device> out;
    for (int i = 0; i < n; ++i) {
        char bdf[32] = {};
        hipDeviceProp_t p{};
        HIP(hipDeviceGetPCIBusId(bdf, sizeof(bdf), i));
        HIP(hipGetDeviceProperties(&p, i));
        std::string b(bdf), a(p.gcnArchName);
        std::transform(b.begin(), b.end(), b.begin(), [](unsigned char c) { return static_cast<char>(std::tolower(c)); });
        a = a.substr(0, a.find(':'));
        if (!std::regex_match(b, std::regex("[0-9a-f]{4}:[0-9a-f]{2}:[0-9a-f]{2}\\.[0-7]")) ||
            !std::regex_match(a, std::regex("gfx[0-9a-f]+")))
            throw std::runtime_error("unexpected HIP identity");
        for (const auto &d : out) if (d.bdf == b) throw std::runtime_error("duplicate BDF");
        out.push_back({i, b, a});
    }
    return out;
}
static void list(const std::vector<Device> &ds) {
    int runtime = 0, driver = 0, rccl = 0;
    HIP(hipRuntimeGetVersion(&runtime));
    HIP(hipDriverGetVersion(&driver));
    NCCL(ncclGetVersion(&rccl));
    std::cout << "{\"schema\":1,\"runtime\":" << runtime << ",\"driver\":" << driver
              << ",\"rccl\":" << rccl << ",\"devices\":[";
    for (std::size_t i = 0; i < ds.size(); ++i) {
        if (i) std::cout << ',';
        std::cout << "{\"ordinal\":" << ds[i].ordinal << ",\"bdf\":\"" << ds[i].bdf
                  << "\",\"arch\":\"" << ds[i].arch << "\"}";
    }
    std::cout << "]}\n";
}
// A small tensor-parallel workload: each GPU multiplies its local A/B
// shards; all-reduce then combines the independently checked partials.
__global__ void local_gemm(float *out,const float *a,const float *b,std::size_t n) {
    for (std::size_t i=blockIdx.x*blockDim.x+threadIdx.x;i<n;i+=std::size_t(gridDim.x)*blockDim.x) {
        float v=0;
        for (unsigned k=0;k<collective::gemm_inner;++k)
            v+=a[(i/collective::gemm_cols)*collective::gemm_inner+k]*b[k*collective::gemm_cols+i%collective::gemm_cols];
        out[i]=v;
    }
}
template <typename T> struct Rank {
    int device;
    unsigned rank;
    std::size_t ns, nr;
    T *src = nullptr, *dst = nullptr;
    hipStream_t stream = nullptr;
    ncclComm_t comm = nullptr;
    std::vector<T> host;
    Rank(int d, unsigned r, std::size_t s, std::size_t t)
        : device(d), rank(r), ns(s), nr(t), host(std::max(s,t)+2*collective::guard) {}
    void allocate() {
        HIP(hipSetDevice(device));
        HIP(hipMalloc(reinterpret_cast<void **>(&src), (ns+2*collective::guard)*sizeof(T)));
        HIP(hipMalloc(reinterpret_cast<void **>(&dst), (nr+2*collective::guard)*sizeof(T)));
        for (auto *ptr : {src,dst}) {
            hipPointerAttribute_t a{};
            HIP(hipPointerGetAttributes(&a,ptr));
            if (a.type != hipMemoryTypeDevice || a.device != device || a.isManaged)
                throw std::runtime_error("incorrect allocation ownership");
        }
        HIP(hipStreamCreateWithFlags(&stream, hipStreamNonBlocking));
    }
    T expected(std::size_t i, bool source, bool completed, const std::string &op,
               unsigned ranks, std::size_t n, unsigned it, unsigned ep) const {
        const auto count = source ? ns : nr;
        if (i < collective::guard || i >= count+collective::guard)
            return static_cast<T>(static_cast<float>(collective::guard_value(rank,i,source,it,ep)));
        const auto k = i-collective::guard;
        return static_cast<T>(static_cast<float>(source ?
            (op=="sharded-gemm" ? collective::partial(rank,k,it,ep) : collective::input(rank,k,it,ep)) :
            completed ? collective::output(op,rank,ranks,k,n,it,ep) :
            (op=="sharded-gemm" ? -32768 : collective::poison)));
    }
    void initialize(const std::string &op, unsigned ranks, std::size_t n, unsigned it, unsigned ep) {
        HIP(hipSetDevice(device));
        for (bool source : {true,false}) {
            const auto count = (source?ns:nr)+2*collective::guard;
            for (std::size_t i=0;i<count;++i) {
                host[i]=expected(i,source,false,op,ranks,n,it,ep);
                if (op=="sharded-gemm" && source && i>=collective::guard && i<count-collective::guard)
                    host[i]=static_cast<T>(static_cast<float>(collective::poison));
            }
            HIP(hipMemcpy(source?src:dst,host.data(),count*sizeof(T),hipMemcpyHostToDevice));
        }
        HIP(hipDeviceSynchronize());
        if (op=="sharded-gemm") {
            const auto rows=n/collective::gemm_cols;
            std::vector<float> a(rows*collective::gemm_inner), b(collective::gemm_inner*collective::gemm_cols);
            for (std::size_t i=0;i<a.size();++i)
                a[i]=static_cast<float>(collective::matrix_a(rank,i/collective::gemm_inner,i%collective::gemm_inner,it,ep));
            for (std::size_t i=0;i<b.size();++i)
                b[i]=static_cast<float>(collective::matrix_b(rank,i/collective::gemm_cols,i%collective::gemm_cols,it,ep));
            float *da=nullptr,*db=nullptr;
            HIP(hipMalloc(reinterpret_cast<void **>(&da),a.size()*sizeof(float)));
            HIP(hipMalloc(reinterpret_cast<void **>(&db),b.size()*sizeof(float)));
            HIP(hipMemcpy(da,a.data(),a.size()*sizeof(float),hipMemcpyHostToDevice));
            HIP(hipMemcpy(db,b.data(),b.size()*sizeof(float),hipMemcpyHostToDevice));
            hipLaunchKernelGGL(local_gemm,dim3(static_cast<unsigned>(std::min<std::size_t>((n+255)/256,4096))),
                               dim3(256),0,stream,reinterpret_cast<float *>(src+collective::guard),da,db,n);
            HIP(hipGetLastError());
            HIP(hipStreamSynchronize(stream));
            HIP(hipFree(da));
            HIP(hipFree(db));
        }
    }
    std::uint64_t verify(bool completed, const std::string &op, unsigned ranks,
                         std::size_t n, unsigned it, unsigned ep) {
        HIP(hipSetDevice(device));
        std::uint64_t checked=0;
        for (bool source : {true,false}) {
            const auto count=(source?ns:nr)+2*collective::guard;
            HIP(hipMemcpy(host.data(),source?src:dst,count*sizeof(T),hipMemcpyDeviceToHost));
            for (std::size_t i=0;i<count;++i) {
                const auto want=expected(i,source,completed,op,ranks,n,it,ep);
                // Float payloads and sums remain exactly representable.
                // NaN and infinities also fail comparison.
                if (static_cast<float>(host[i])!=static_cast<float>(want))
                    throw std::runtime_error("data mismatch rank="+std::to_string(rank)+
                        " word="+std::to_string(i)+" source="+std::to_string(source)+
                        " iteration="+std::to_string(it)+" epoch="+std::to_string(ep));
            }
            checked+=count;
        }
        HIP(hipDeviceSynchronize());
        return checked;
    }
    void destroy() {
        HIP(hipSetDevice(device));
        HIP(hipStreamDestroy(stream));
        HIP(hipFree(src));
        HIP(hipFree(dst));
    }
};

template <typename T> static void run(const std::vector<Device> &ds, const std::string &op,
                    const std::string &dtype, ncclDataType_t type, unsigned n,
                    unsigned iterations, unsigned epochs) {
    const auto ranks=static_cast<unsigned>(ds.size());
    std::vector<int> ordinals;
    for (const auto &d: ds) ordinals.push_back(d.ordinal);
    double seconds=0.0;
    std::uint64_t checks=0;
    for (unsigned ep=0;ep<epochs;++ep) {
        std::vector<ncclComm_t> comms(ranks,nullptr);
        std::vector<Rank<T>> states;
        states.reserve(ranks);
        // Every epoch recreates all communicators, streams and buffers.
        try {
            NCCL(ncclCommInitAll(comms.data(),static_cast<int>(ranks),ordinals.data()));
            for (unsigned r=0;r<ranks;++r) {
                states.emplace_back(ordinals[r],r,collective::send_count(op,n,ranks),
                                    collective::recv_count(op,n,ranks));
                states.back().comm=comms[r];
                int observed_count=0, observed_rank=-1, observed_device=-1;
                NCCL(ncclCommCount(comms[r],&observed_count));
                NCCL(ncclCommUserRank(comms[r],&observed_rank));
                NCCL(ncclCommCuDevice(comms[r],&observed_device));
                if (observed_count!=static_cast<int>(ranks) ||
                    observed_rank!=static_cast<int>(r) || observed_device!=ordinals[r])
                    throw std::runtime_error("RCCL communicator rank/device mismatch");
                states.back().allocate();
            }
            for (unsigned it=0;it<iterations;++it) {
                for (auto &r:states) {
                    r.initialize(op,ranks,n,it,ep);
                    checks+=r.verify(false,op,ranks,n,it,ep);
                }
                const auto start=std::chrono::steady_clock::now();
                NCCL(ncclGroupStart());
                for (auto &r:states) {
                    HIP(hipSetDevice(r.device));
                    auto *s=r.src+collective::guard;
                    auto *d=r.dst+collective::guard;
                    if (op=="all-reduce" || op=="sharded-gemm") NCCL(ncclAllReduce(s,d,n,type,ncclSum,r.comm,r.stream));
                    else if (op=="all-gather") NCCL(ncclAllGather(s,d,n,type,r.comm,r.stream));
                    else if (op=="reduce-scatter") NCCL(ncclReduceScatter(s,d,n,type,ncclSum,r.comm,r.stream));
                    else NCCL(ncclBroadcast(s,d,n,type,static_cast<int>((it+ep)%ranks),r.comm,r.stream));
                }
                NCCL(ncclGroupEnd());
                for (auto &r:states) {
                    HIP(hipSetDevice(r.device));
                    HIP(hipStreamSynchronize(r.stream));
                    ncclResult_t async=ncclSuccess;
                    NCCL(ncclCommGetAsyncError(r.comm,&async));
                    NCCL(async);
                }
                seconds+=std::chrono::duration<double>(std::chrono::steady_clock::now()-start).count();
                for (auto &r:states) checks+=r.verify(true,op,ranks,n,it,ep);
            }
            for (auto &r:states) {
                HIP(hipSetDevice(r.device));
                NCCL(ncclCommDestroy(r.comm));
                comms[r.rank]=nullptr;
                r.comm=nullptr;
                r.destroy();
            }
        } catch (...) {
            // Abort is best effort; the supervisor bounds a stuck process.
            // Do not reset a GPU or mutate system configuration.
            for (auto comm:comms) if (comm) (void)ncclCommAbort(comm);
            throw;
        }
    }
    if (!(seconds>0.0)) throw std::runtime_error("invalid timing");
    std::cout<<std::setprecision(17)<<"{\"schema\":1,\"op\":\""<<op<<"\",\"dtype\":\""<<dtype
        <<"\",\"count\":"<<n<<",\"iterations\":"<<iterations<<",\"epochs\":"<<epochs
        <<",\"checked_words\":"<<checks<<",\"seconds\":"<<seconds<<",\"ranks\":[";
    for (unsigned r=0;r<ranks;++r) {
        if (r) std::cout<<',';
        std::cout<<'"'<<ds[r].bdf<<'"';
    }
    std::cout<<"],\"status\":\"PASS\"}\n";
}
int main(int argc,char **argv) {
    try {
        const auto all=inventory();
        if (argc==2 && std::string(argv[1])=="--list") { list(all); return 0; }
        if (argc<8 || argc>22) throw std::runtime_error("usage: rccl-worker OP int32|float32|float16|bfloat16 COUNT ITERATIONS EPOCHS BDF BDF [...]");
        std::string op(argv[1]),dtype(argv[2]);
        if (op!="all-reduce" && op!="all-gather" && op!="reduce-scatter" && op!="broadcast" && op!="sharded-gemm")
            throw std::runtime_error("invalid operation");
        const auto n=number(argv[3],1,1024*1024), it=number(argv[4],2,128), ep=number(argv[5],2,8);
        if (op=="sharded-gemm" && (dtype!="float32" || n%collective::gemm_cols))
            throw std::runtime_error("sharded GEMM requires float32 and complete 32-column rows");
        std::vector<Device> selected;
        for (int i=6;i<argc;++i) {
            const std::string b(argv[i]);
            auto found=std::find_if(all.begin(),all.end(),[&](const Device &d){return d.bdf==b && d.arch=="gfx1030";});
            if (found==all.end() || std::any_of(selected.begin(),selected.end(),[&](const Device &d){return d.bdf==b;}))
                throw std::runtime_error("unavailable or duplicate approved rank");
            selected.push_back(*found);
        }
        if (it<selected.size()) throw std::runtime_error("iterations must cover every broadcast root");
        if (dtype=="int32") run<std::int32_t>(selected,op,dtype,ncclInt32,n,it,ep);
        else if (dtype=="float32") run<float>(selected,op,dtype,ncclFloat32,n,it,ep);
        else if (dtype=="float16") run<__half>(selected,op,dtype,ncclFloat16,n,it,ep);
        else if (dtype=="bfloat16") run<hip_bfloat16>(selected,op,dtype,ncclBfloat16,n,it,ep);
        else throw std::runtime_error("invalid dtype");
        return 0;
    } catch (const std::exception &e) {
        std::cerr<<"RCCL worker failure: "<<e.what()<<'\n';
        return 1;
    }
}
