#include "flow/timing.hpp"

#include <array>
#include <iostream>
#include <limits>

int main() {
    using flow::Reason;
    constexpr double kSpeed = 0.5;
    const flow::MatchConfig config;
    const std::array<std::int64_t, 4> times{0, 40'000'000, 140'000'000, 200'000'000};
    const std::array<double, 4> distances{0, .02, .07, .10};
    flow::FrameView first{}, second{};
    first.time_domain = second.time_domain = "camera-1";
    for (std::size_t i = 1; i < times.size(); ++i) {
        first.timestamp_ns = times[i - 1];
        second.timestamp_ns = times[i];
        const auto timing = flow::check_timing(first, second, config);
        const auto velocity = (distances[i] - distances[i - 1]) / (timing.dt_ns / 1e9);
        if (timing.reason != Reason::OK || velocity < kSpeed - 1e-12 || velocity > kSpeed + 1e-12) {
            std::cerr << "Failed variable timing case " << i << '\n';
            return 1;
        }
    }
    struct Case {
        std::int64_t start;
        std::int64_t stop;
        Reason expected;
    };
    const std::array<Case, 7> cases{{
        {0, 1'000, Reason::TIME_TOO_SHORT}, {0, 10'000'000'000, Reason::TIME_GAP},
        {7, 7, Reason::TIME_NON_MONOTONIC}, {7, 6, Reason::TIME_NON_MONOTONIC},
        {0, config.min_dt_ns, Reason::OK}, {0, config.max_dt_ns, Reason::OK},
        {std::numeric_limits<std::int64_t>::max(), 0, Reason::TIME_NON_MONOTONIC},
    }};
    for (const auto& test : cases) {
        first.timestamp_ns = test.start;
        second.timestamp_ns = test.stop;
        const auto result = flow::check_timing(first, second, config);
        if (result.reason != test.expected || result.dt_ns != test.stop - test.start) {
            std::cerr << "Unexpected result for timestamps " << test.start << ' ' << test.stop << '\n';
            return 1;
        }
    }
    second.time_domain = "video-pts";
    return flow::check_timing(first, second, config).reason == Reason::TIME_DOMAIN_MISMATCH ? 0 : 1;
}
