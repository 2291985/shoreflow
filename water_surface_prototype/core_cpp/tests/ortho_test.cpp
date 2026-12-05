#include "flow/engine.hpp"
#include "flow/geometry.hpp"

#include <algorithm>
#include <cmath>
#include <iostream>
#include <stdexcept>

namespace {

using namespace flow;
using Bytes = std::vector<std::uint8_t>;
constexpr int width = 184, height = 150;
constexpr std::int64_t cadence = 40'000'000;

void require(bool condition, const char* message) {
    if (!condition) {
        throw std::runtime_error(message);
    }
}

ImageView view(const Bytes& bytes) {
    return {bytes.data(), bytes.size(), width, height, width, 1};
}

std::uint32_t hash(std::uint32_t n) {
    n = (n ^ 61) ^ (n >> 16);
    n *= 9;
    n ^= n >> 4;
    n *= 0x27d4eb2d;
    return n ^ (n >> 15);
}

std::uint8_t noise(int x, int y, int i) {
    return static_cast<std::uint8_t>(hash(static_cast<std::uint32_t>(1397 * y + x + 99259 * i)) & 255);
}

double texture(double x, double y) {
    const int ix = static_cast<int>(std::floor(x)), iy = static_cast<int>(std::floor(y));
    const double dx = x - ix, dy = y - iy;
    const double top = (1 - dx) * noise(ix, iy, 0) + dx * noise(ix + 1, iy, 0);
    const double bottom = (1 - dx) * noise(ix, iy + 1, 0) + dx * noise(ix + 1, iy + 1, 0);
    return (1 - dy) * top + dy * bottom;
}

Calibration identity_calibration() {
    return {{{{Point{0, 0}, Point{0, 0}}, {Point{width - 1, 0}, Point{(width - 1) * 0.01, 0}},
              {Point{width - 1, height - 1}, Point{(width - 1) * 0.01, (height - 1) * 0.01}},
              {Point{0, height - 1}, Point{0, (height - 1) * 0.01}}}}, true};
}

Calibration tilted_calibration() {
    const Homography warp{{1.22, 0.10, 14, -0.015, 1.32, 18, 0.0009, 0.0022, 1}};
    Calibration calibration;
    calibration.water_plane_confirmed = true;
    const std::array<Point, 4> domain{Point{0, 0}, Point{128, 0}, Point{128, 108}, Point{0, 108}};
    for (std::size_t i = 0; i < domain.size(); ++i) {
        calibration.controls[i] = {*warp.project(domain[i]), Point{domain[i].x * 0.01, domain[i].y * 0.01}};
    }
    return calibration;
}

MatchConfig config() {
    MatchConfig options;
    options.profile = MatchProfile::ortho_ensemble_nmt_v1;
    options.grid_step_px = 18;
    options.window_px = 20;
    options.search_radius_px = 7;
    options.min_coverage = 0.4;
    return options;
}

OrthoInput input_for(const std::vector<Bytes>& frames, const Bytes& mask, Calibration calibration) {
    OrthoInput input;
    input.calibration = calibration;
    input.water_mask = view(mask);
    for (std::size_t i = 0; i < frames.size(); ++i) {
        input.frames.push_back({FrameView{view(frames[i]), static_cast<std::uint32_t>(i),
            static_cast<std::int64_t>(i) * cadence, "video"}, {}});
    }
    return input;
}

Point median_velocity(const PairResult& result) {
    std::vector<double> u, v;
    for (const auto& cell : result.cells) {
        if (cell.metric_valid) {
            u.push_back(cell.velocity_m_s->x);
            v.push_back(cell.velocity_m_s->y);
        }
    }
    require(!u.empty(), "Expected metric vectors");
    std::sort(u.begin(), u.end());
    std::sort(v.begin(), v.end());
    return {u[u.size() / 2], v[v.size() / 2]};
}

void check_exact_and_noise(const Bytes& mask) {
    std::vector<Bytes> frames(7, Bytes(width * height));
    for (int i = 0; i < 7; ++i) {
        for (int y = 0; y < height; ++y) {
            for (int x = 0; x < width; ++x) {
                frames[i][y * width + x] = noise(x - 2 * i, y + i, 0);
            }
        }
    }
    auto input = input_for(frames, mask, identity_calibration());
    PairResult result;
    analyze_ortho_sequence(input, config(), result);
    require(result.summary.metric_coverage > 0.9 && result.ensemble_pair_count == 6, "Exact shift coverage/support");
    const auto velocity = median_velocity(result);
    require(std::abs(velocity.x - 0.5) < 1e-12 && std::abs(velocity.y + 0.25) < 1e-12, "Exact integer translation");
    require(result.grid_spacing_m && std::abs(*result.grid_spacing_m - 0.18) < 1e-12, "Isotropic metric grid spacing");
    for (int y = 0; y < height; ++y) {
        for (int x = 0; x < width; ++x) {
            frames[6][y * width + x] = noise(x, y, 9);
        }
    }
    analyze_ortho_sequence(input, config(), result);
    require(result.summary.metric_coverage > 0.85, "Ensemble retains coverage when one pair decorrelates");
    const auto denoised = median_velocity(result);
    require(std::hypot(denoised.x - 0.5, denoised.y + 0.25) < 0.02, "Mean NCC suppresses uncorrelated pair noise");
    auto legacy = config();
    legacy.profile = MatchProfile::legacy;
    analyze_pose_checked_pair({input.frames[5].frame, input.frames[6].frame, view(mask), view(mask), input.calibration}, legacy, result);
    require(result.summary.metric_coverage < 0.1 && !result.flow_regime, "Single-pair control and legacy result reuse");
    analyze_pose_checked_pair({input.frames[5].frame, input.frames[6].frame, view(mask), view(mask), input.calibration}, config(), result);
    require(result.reason == Reason::SINGLE_PAIR_LOW_CONFIDENCE && !result.summary.median_speed_m_s, "Ortho needs two frame pairs");
}

void check_tilted_and_pose(const Bytes& mask) {
    const auto calibration = tilted_calibration();
    const auto transform = calibrate(calibration, width, height);
    require(transform.image_to_world.has_value(), "Tilted synthetic control geometry");
    std::vector<Bytes> frames(7, Bytes(width * height));
    for (int i = 0; i < 7; ++i) {
        const int tx = i % 3, ty = -(i % 2);
        for (int y = 0; y < height; ++y) {
            for (int x = 0; x < width; ++x) {
                const auto point = transform.image_to_world->project(Point{static_cast<double>(x - tx), static_cast<double>(y - ty)});
                if (point) {
                    frames[i][y * width + x] = static_cast<std::uint8_t>(std::lround(texture(
                        (point->x - 0.60 * i * 0.04) / 0.024, (point->y + 0.26 * i * 0.04) / 0.024)));
                }
            }
        }
    }
    auto input = input_for(frames, mask, calibration);
    for (std::size_t i = 0; i < frames.size(); ++i) {
        input.frames[i].anchor_to_frame = SimilarityPose{1, 0, static_cast<double>(i % 3), -static_cast<double>(i % 2)};
    }
    input.water_depth_m = 0.6;
    PairResult result;
    analyze_ortho_sequence(input, config(), result);
    require(result.reason == Reason::OK && result.summary.metric_coverage > 0.8, "Perspective and anchor pose coverage");
    const auto velocity = median_velocity(result);
    require(std::hypot(velocity.x - 0.60, velocity.y + 0.26) < 0.04, "Rectified perspective velocity recovery");
    require(result.flow_regime && result.flow_regime->froude_number &&
        std::abs(*result.flow_regime->froude_number - std::hypot(0.60, 0.26) / std::sqrt(9.81 * 0.6)) < 0.02,
        "Published rectified speed gives analytic Froude number");
    input.frames[6].frame.timestamp_ns += 180'000'000;
    analyze_ortho_sequence(input, config(), result);
    require(result.reason == Reason::TIME_GAP && result.dt_ns == 220'000'000 && result.ensemble_pair_count == 0 &&
        result.flow_regime && !result.flow_regime->froude_number, "VFR discontinuity and hydraulic withdrawal");
}

void check_slow(const Bytes& mask) {
    std::vector<Bytes> frames(7, Bytes(width * height));
    for (int i = 0; i < 7; ++i) {
        for (int y = 0; y < height; ++y) {
            for (int x = 0; x < width; ++x) {
                frames[i][y * width + x] = static_cast<std::uint8_t>(std::lround(texture((x - 0.4 * i) / 2, y / 2.0)));
            }
        }
    }
    const auto input = input_for(frames, mask, identity_calibration());
    PairResult result;
    analyze_ortho_sequence(input, config(), result);
    require(result.summary.metric_coverage > 0.8, "Slow-flow metric coverage");
    const auto long_interval = std::count_if(result.cells.begin(), result.cells.end(), [](const CellResult& cell) {
        return cell.metric_valid && cell.diagnostics.match_dt_ns && *cell.diagnostics.match_dt_ns == 3 * cadence;
    });
    require(long_interval > 30 && result.dt_ns == cadence && result.ensemble_reference_dt_ns == cadence,
        "Adapt slow matching interval without changing the public pair time");
    require(std::abs(median_velocity(result).x - 0.1) < 0.02, "Slow velocity converts with selected interval");
}

}  // namespace

int main() {
    try {
        const Bytes mask(width * height, 255);
        check_exact_and_noise(mask);
        check_tilted_and_pose(mask);
        check_slow(mask);
    } catch (const std::exception& error) {
        std::cerr << error.what() << '\n';
        return 1;
    }
}
