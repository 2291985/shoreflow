#include "flow/timing.hpp"

#include <stdexcept>

namespace flow {

PairTiming check_timing(const FrameView& first, const FrameView& second, const MatchConfig& config) {
    if (config.min_dt_ns < 1 || config.max_dt_ns < config.min_dt_ns) {
        throw std::invalid_argument("Invalid pair timing range");
    }
    if (first.time_domain.empty() || first.time_domain != second.time_domain) {
        return {0, Reason::TIME_DOMAIN_MISMATCH};
    }
    if (first.timestamp_ns < 0 || second.timestamp_ns < 0) {
        return {0, Reason::TIME_NON_MONOTONIC};
    }
    const auto dt_ns = second.timestamp_ns - first.timestamp_ns;
    if (dt_ns <= 0) {
        return {dt_ns, Reason::TIME_NON_MONOTONIC};
    }
    if (dt_ns < config.min_dt_ns) {
        return {dt_ns, Reason::TIME_TOO_SHORT};
    }
    if (dt_ns > config.max_dt_ns) {
        return {dt_ns, Reason::TIME_GAP};
    }
    return {dt_ns, Reason::OK};
}

}  // namespace flow
