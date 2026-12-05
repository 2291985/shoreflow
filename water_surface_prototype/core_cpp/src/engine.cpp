#include "flow/engine.hpp"

#include "flow/geometry.hpp"
#include "flow/ncc.hpp"
#include "flow/timing.hpp"

#include <algorithm>
#include <cmath>
#include <stdexcept>

namespace flow {

Summary summarize(const std::vector<CellResult>& cells, double min_coverage);

void validate_match_config(const MatchConfig& config) {
    if (config.grid_step_px < 1 || config.window_px < 2 || config.window_px > 128 ||
        config.window_px % 2 || config.search_radius_px < 2 || config.search_radius_px > 64 ||
        !(config.min_texture_std > 0 && config.min_ncc >= 0 && config.min_ncc <= 1 &&
          config.min_peak_gap > 0 && config.max_fb_error_px > 0 && config.max_static_motion_px > 0 &&
          config.min_coverage >= 0 && config.min_coverage <= 1)) {
        throw std::invalid_argument("Invalid measurement configuration");
    }
}

namespace {

bool mask_window(ImageView mask, int x, int y, int margin) {
    if (!contains_window(mask, x, y, margin, 0)) {
        return false;
    }
    for (int j = y - margin; j < y + margin; ++j) {
        for (int i = x - margin; i < x + margin; ++i) {
            if (!pixel(mask, i, j)) {
                return false;
            }
        }
    }
    return true;
}

std::optional<Point> mask_center(ImageView mask) {
    int left = mask.width, right = -1, top = mask.height, bottom = -1;
    for (int y = 0; y < mask.height; ++y) {
        for (int x = 0; x < mask.width; ++x) {
            if (pixel(mask, x, y)) {
                left = std::min(left, x);
                right = std::max(right, x);
                top = std::min(top, y);
                bottom = std::max(bottom, y);
            }
        }
    }
    if (right < left) {
        return std::nullopt;
    }
    return Point{left + (right - left) / 2.0, top + (bottom - top) / 2.0};
}

Reason quality_for_pair(const PairInput& input, const MatchConfig& config) {
    constexpr int radius = 4;
    const auto center = mask_center(input.static_mask);
    if (!center) {
        return Reason::STATIC_REFERENCE_UNRELIABLE;
    }
    const auto x = static_cast<int>(center->x);
    const auto y = static_cast<int>(center->y);
    if (!mask_window(input.static_mask, x, y, config.window_px / 2 + radius)) {
        return Reason::STATIC_REFERENCE_UNRELIABLE;
    }
    auto pose_config = config;
    pose_config.profile = MatchProfile::legacy;
    const auto match = match_ncc(input.first.y8, input.second.y8, x, y, radius, pose_config);
    if (match.reason != Reason::OK) {
        return Reason::STATIC_REFERENCE_UNRELIABLE;
    }
    return std::hypot(match.shift.x, match.shift.y) > config.max_static_motion_px
        ? Reason::CAMERA_MOVED : Reason::OK;
}

bool inside_controls(Point p, const Calibration& calibration) {
    bool positive = false, negative = false;
    for (std::size_t i = 0; i < calibration.controls.size(); ++i) {
        const auto a = calibration.controls[i].image_px;
        const auto b = calibration.controls[(i + 1) % 4].image_px;
        const auto cross = (b.x - a.x) * (p.y - a.y) - (b.y - a.y) * (p.x - a.x);
        positive |= cross > 1e-8;
        negative |= cross < -1e-8;
    }
    return !(positive && negative);
}

void measure_cell(CellResult& cell, const PairInput& input, const MatchConfig& config,
                  const CalibrationResult& cal, double dt) {
    const auto x = static_cast<int>(cell.position_px.x);
    const auto y = static_cast<int>(cell.position_px.y);
    auto radius = config.search_radius_px;
    auto local = config;
    auto match = match_ncc(input.first.y8, input.second.y8, x, y, radius, local);
    if (config.profile == MatchProfile::ncc_robust_v2) {
        // A larger template can recover weak texture; a clipped peak needs more range.
        auto retry = local;
        auto retry_radius = radius;
        if (match.reason == Reason::LOW_TEXTURE || match.reason == Reason::POOR_MATCH) {
            retry.window_px = std::min(128, local.window_px + 2 * ((local.window_px + 4) / 6));
        } else if (match.reason == Reason::SEARCH_LIMIT) {
            retry_radius = std::min(64, radius + (radius + 1) / 2);
        }
        if ((retry.window_px != local.window_px || retry_radius != radius) &&
            mask_window(input.water_mask, x, y, retry.window_px / 2 + retry_radius)) {
            auto candidate = match_ncc(input.first.y8, input.second.y8, x, y, retry_radius, retry);
            if (candidate.reason == Reason::OK) {
                match = candidate;
                local = retry;
                radius = retry_radius;
            }
        }
    }
    cell.diagnostics = match.diagnostics;
    cell.reason = match.reason;
    if (match.reason != Reason::OK) {
        return;
    }
    const auto [dx, dy] = match.shift;
    const Point destination{x + dx, y + dy};
    const auto end_x = static_cast<int>(std::round(destination.x));
    const auto end_y = static_cast<int>(std::round(destination.y));
    if (!mask_window(input.water_mask, end_x, end_y, local.window_px / 2)) {
        cell.reason = Reason::OUTSIDE_ROI;
        return;
    }
    const auto back = match_ncc(input.second.y8, input.first.y8, end_x, end_y, radius, local);
    if (back.reason != Reason::OK) {
        cell.reason = Reason::FB_FAIL;
        cell.flags.push_back(back.reason);
        return;
    }
    const auto error = std::hypot(dx + back.shift.x, dy + back.shift.y);
    cell.diagnostics.fb_error_px = error;
    if (error > config.max_fb_error_px) {
        cell.reason = Reason::FB_FAIL;
        return;
    }
    cell.displacement_px = match.shift;
    cell.pixel_valid = true;
    cell.diagnostics.temporal_support = 1;
    cell.confidence = std::clamp(*match.diagnostics.ncc, 0.0, 1.0);
    if (!cal.image_to_world) {
        cell.reason = cal.reason;
        return;
    }
    if (!inside_controls(cell.position_px, *input.calibration) ||
        !inside_controls(destination, *input.calibration)) {
        cell.reason = Reason::PROJECTION_INVALID;
        return;
    }
    cell.position_m = cal.image_to_world->project(cell.position_px);
    const auto end = cal.image_to_world->project(destination);
    if (!cell.position_m || !end) {
        cell.reason = Reason::PROJECTION_INVALID;
        return;
    }
    const Point velocity{(end->x - cell.position_m->x) / dt, (end->y - cell.position_m->y) / dt};
    cell.velocity_m_s = velocity;
    cell.metric_valid = true;
    if (std::hypot(velocity.x, velocity.y) >= 0.05) {
        const double direction = std::atan2(velocity.y, velocity.x) * (180 / std::acos(-1.0));
        const double angle = direction < 0 ? direction + 360 : direction;
        cell.direction_deg = angle >= 360 ? 0 : angle;
    }
}

void analyze(const PairInput& input, const MatchConfig& config, PairResult& result, bool pose_checked) {
    const auto w = input.first.y8.width, h = input.first.y8.height;
    for (const auto image : {input.first.y8, input.second.y8, input.water_mask, input.static_mask}) {
        if (!valid_image(image) || image.width != w || image.height != h) {
            throw std::invalid_argument("Invalid image view or inconsistent dimensions");
        }
    }
    validate_match_config(config);
    const auto timing = check_timing(input.first, input.second, config);
    result.from_id = input.first.id;
    result.to_id = input.second.id;
    result.dt_ns = timing.dt_ns;
    result.reason = timing.reason;
    result.flags.clear();
    result.cells.clear();
    result.flow_regime.reset();
    result.gsd_m_per_px.reset();
    result.grid_spacing_m.reset();
    result.ensemble_reference_dt_ns.reset();
    result.ensemble_pair_count = 0;
    if (result.reason == Reason::OK && !pose_checked) {
        result.reason = quality_for_pair(input, config);
    }
    const auto cal = input.calibration ? calibrate(*input.calibration, w, h)
        : CalibrationResult{Reason::CAL_UNVERIFIED, std::nullopt};
    if (!cal.image_to_world) {
        result.flags.push_back(cal.reason);
    }
    const int step = config.grid_step_px;
    const int margin = config.window_px / 2 + config.search_radius_px;
    for (std::int64_t y = step, row = 0; y <= h - step; y += step, ++row) {
        for (std::int64_t x = step, column = 0; x <= w - step; x += step, ++column) {
            CellResult cell;
            cell.row = row;
            cell.column = column;
            cell.position_px = {static_cast<double>(x), static_cast<double>(y)};
            cell.eligible = mask_window(input.water_mask, x, y, margin);
            if (!cell.eligible) {
                cell.reason = Reason::OUTSIDE_ROI;
            } else if (result.reason != Reason::OK) {
                cell.reason = result.reason;
            } else {
                measure_cell(cell, input, config, cal, timing.dt_ns / 1e9);
            }
            result.cells.push_back(std::move(cell));
        }
    }
    result.summary = summarize(result.cells, config.min_coverage);
}

}  // namespace

Reason verify_static_reference(FrameView first, FrameView second, ImageView static_mask, const MatchConfig& config) {
    return quality_for_pair({first, second, {}, static_mask, std::nullopt}, config);
}

void analyze_pair(const PairInput& input, const MatchConfig& config, PairResult& result) {
    if (is_ortho_profile(config.profile)) {
        analyze_ortho_sequence({{{input.first, {}}, {input.second, {}}}, input.water_mask, input.calibration,
                                {}, {}, input.static_mask}, config, result);
        return;
    }
    analyze(input, config, result, false);
}

void analyze_pose_checked_pair(const PairInput& input, const MatchConfig& config, PairResult& result) {
    if (is_ortho_profile(config.profile)) {
        analyze_ortho_sequence({{{input.first, {}}, {input.second, {}}}, input.water_mask, input.calibration,
                                {}, {}, {}}, config, result);
        return;
    }
    analyze(input, config, result, true);
}

}  // namespace flow
