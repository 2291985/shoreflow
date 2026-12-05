#include "flow/ncc.hpp"

#include <cstdint>
#include <iostream>
#include <vector>

int main() {
    constexpr int width = 80, height = 68, stride = 176;
    std::vector<std::uint8_t> a(stride * height), b(stride * height);
    std::uint32_t state = 42;
    for (int y = 0; y < height; ++y) {
        for (int x = 0; x < width; ++x) {
            state = state * 1664525 + 1013904223;
            a[y * stride + x * 2] = static_cast<std::uint8_t>(state >> 24);
        }
        for (int x = 0; x < width - 3; ++x) {
            b[y * stride + (x + 3) * 2] = a[y * stride + x * 2];
        }
    }
    const flow::ImageView first{a.data(), a.size(), width, height, stride, 2};
    const flow::ImageView second{b.data(), b.size(), width, height, stride, 2};
    const auto moved = flow::match_ncc(first, second, 40, 34, 8, flow::MatchConfig{});
    if (moved.reason != flow::Reason::OK || moved.shift.x != 3 || moved.shift.y != 0) {
        std::cerr << "Padded frame did not preserve exactly 3 px shift\n";
        return 1;
    }
    for (bool transpose : {false, true}) {
        std::vector<std::uint8_t> left(width * height), right(width * height);
        for (int y = 0; y < height; ++y) {
            for (int x = 0; x < width; ++x) {
                const auto across = transpose ? y : x;
                const auto along = transpose ? x : y;
                left[y * width + x] = a[(along % height) * stride + (across % 7) * 2];
                right[y * width + x] = a[(along % height) * stride + ((across + 5) % 7) * 2];
            }
        }
        const flow::ImageView lhs{left.data(), left.size(), width, height, width, 1};
        const flow::ImageView rhs{right.data(), right.size(), width, height, width, 1};
        const auto aliased = flow::match_ncc(lhs, rhs, 40, 34, 8, flow::MatchConfig{});
        if (aliased.reason != flow::Reason::AMBIGUOUS_PEAK) {
            std::cerr << "Periodic ambiguity was accepted\n";
            return 1;
        }
    }
    return 0;
}
