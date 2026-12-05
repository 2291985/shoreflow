#pragma once

#include "flow/types.hpp"

namespace flow {

struct PtvImage {
    const std::vector<std::uint8_t>* pixels;
    const std::vector<int>* water_integral;
    double time_s;
};

struct PtvCell {
    Point velocity;
    int tracks = 0;
    int moving_tracks = 0;
    int steps = 0;
    double straightness = 0;
    double fb_error = 0;
    double coherence = 0;
};

std::vector<std::vector<std::uint8_t>> temporal_residual(const std::vector<PtvImage>& frames);

std::vector<PtvCell> track_ptv(const std::vector<PtvImage>& frames, int width, int height,
                              int step, double gsd);

}  // namespace flow
