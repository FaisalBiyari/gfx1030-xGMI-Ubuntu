// SPDX-License-Identifier: GPL-2.0-only
#include "../validation/collective_oracle.hpp"
#include <cassert>
#include <set>
#include <vector>
int main() {
    using namespace collective;
    constexpr unsigned ranks=4, n=64;
    assert(send_count("reduce-scatter",n,ranks)==n*ranks);
    assert(recv_count("all-gather",n,ranks)==n*ranks);
    assert(send_count("all-reduce",n,ranks)==n);
    std::set<std::vector<int>> fingerprints;
    for(unsigned ep=0;ep<2;++ep)
      for(unsigned it=0;it<ranks;++it)
        for(unsigned rank=0;rank<ranks;++rank) {
            std::vector<int> values;
            for(unsigned i=0;i<n;++i) {
                values.push_back(input(rank,i,it,ep));
                assert(values.back()>=-8 && values.back()<=8);
                int total=0, shard=0;
                for(unsigned r=0;r<ranks;++r) {
                    total+=input(r,i,it,ep);
                    shard+=input(r,rank*n+i,it,ep);
                    assert(output("all-gather",rank,ranks,r*n+i,n,it,ep)==input(r,i,it,ep));
                }
                assert(output("all-reduce",rank,ranks,i,n,it,ep)==total);
                assert(output("reduce-scatter",rank,ranks,i,n,it,ep)==shard);
                assert(output("broadcast",rank,ranks,i,n,it,ep)==input((it+ep)%ranks,i,it,ep));
                int gemm=0;
                for(unsigned r=0;r<ranks;++r)
                    for(unsigned k=0;k<gemm_inner;++k)
                        gemm+=matrix_a(r,i/gemm_cols,k,it,ep)*matrix_b(r,k,i%gemm_cols,it,ep);
                assert(output("sharded-gemm",rank,ranks,i,n,it,ep)==gemm);
                assert(guard_value(rank,i,true,it,ep)!=guard_value(rank,i,false,it,ep));
            }
            assert(fingerprints.insert(values).second);
        }
}
