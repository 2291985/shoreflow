#pragma once

#include "flow/types.hpp"

namespace flow {

struct PairTiming {
    std::int64_t dt_ns;
    Reason reason;
};

PairTiming check_timing(const FrameView& first, const FrameView& second, const MatchConfig& config);

}  // namespace flow
