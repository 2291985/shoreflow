#include "flow/engine.hpp"

#include "flow/geometry.hpp"
#include "flow/ncc.hpp"
#include "flow/timing.hpp"
#include "ptv.hpp"

#include <algorithm>
#include <cmath>
#include <stdexcept>

namespace flow {

Summary summarize(const std::vector<CellResult>& cells, double min_coverage);
void validate_match_config(const MatchConfig& config);
Reason verify_static_reference(FrameView first, FrameView second, ImageView static_mask, const MatchConfig& config);

namespace {

constexpr std::size_t window_frames = 7;
constexpr int max_side = 512;
constexpr double cadence_ratio = 2.5;
constexpr std::int64_t max_slow_dt_ns = 133'000'000;
constexpr double slow_trigger_px = 1.25;
constexpr double missing_score = -2;

struct Raster {
    Homography world_to_anchor;
    Point origin;
    double gsd;
    int width;
    int height;
    std::vector<std::optional<Point>> anchor;

    Point world(double x, double y) const { return {origin.x + x * gsd, origin.y + y * gsd}; }
};

struct RectifiedFrame {
    std::vector<std::uint8_t> pixels;
    std::vector<int> integral;
    int width;
    int height;

    ImageView image() const { return {pixels.data(), pixels.size(), width, height, static_cast<std::size_t>(width), 1}; }

    bool contains_water(int x, int y, int half) const {
        if (x < half || y < half || x + half > width || y + half > height) {
            return false;
        }
        const int stride = width + 1;
        const int top = (y - half) * stride;
        const int bottom = (y + half) * stride;
        return integral[bottom + x + half] - integral[top + x + half] -
            integral[bottom + x - half] + integral[top + x - half] == 4 * half * half;
    }
};

struct TimedPair {
    std::size_t first;
    std::size_t second;
    std::int64_t dt_ns;
};

struct Ensemble {
    std::int64_t dt_ns = 0;
    std::vector<TimedPair> pairs;
};

double cross(Point a, Point b, Point p) {
    return (b.x - a.x) * (p.y - a.y) - (b.y - a.y) * (p.x - a.x);
}

double quad_area(const std::array<Point, 4>& points) {
    return std::abs(cross(points[0], points[1], points[2]) + cross(points[0], points[2], points[3])) / 2;
}

bool inside_quad(Point point, const std::array<Point, 4>& quad, double tolerance) {
    bool positive = false, negative = false;
    for (std::size_t i = 0; i < quad.size(); ++i) {
        const double side = cross(quad[i], quad[(i + 1) % quad.size()], point);
        positive |= side > tolerance;
        negative |= side < -tolerance;
    }
    return !(positive && negative);
}

bool contains_pixel(ImageView image, Point point) {
    constexpr double tolerance = 1e-7;
    return std::isfinite(point.x) && std::isfinite(point.y) && point.x >= -tolerance &&
        point.y >= -tolerance && point.x <= image.width - 1 + tolerance && point.y <= image.height - 1 + tolerance;
}

Homography inverse(Homography homography, Point reference) {
    const auto& h = homography.coefficients;
    Homography output{{h[4] * h[8] - h[5] * h[7], h[2] * h[7] - h[1] * h[8], h[1] * h[5] - h[2] * h[4],
                       h[5] * h[6] - h[3] * h[8], h[0] * h[8] - h[2] * h[6], h[2] * h[3] - h[0] * h[5],
                       h[3] * h[7] - h[4] * h[6], h[1] * h[6] - h[0] * h[7], h[0] * h[4] - h[1] * h[3]}};
    auto& r = output.coefficients;
    const double denominator = r[6] * reference.x + r[7] * reference.y + r[8];
    for (auto& entry : r) {
        entry /= denominator;
    }
    return output;
}

std::optional<Raster> build_raster(Homography image_to_world, const Calibration& calibration, ImageView mask) {
    std::array<Point, 4> world{}, image{};
    Point low = calibration.controls[0].world_m, high = low;
    for (std::size_t i = 0; i < calibration.controls.size(); ++i) {
        world[i] = calibration.controls[i].world_m;
        image[i] = calibration.controls[i].image_px;
        low = {std::min(low.x, world[i].x), std::min(low.y, world[i].y)};
        high = {std::max(high.x, world[i].x), std::max(high.y, world[i].y)};
    }
    const double area = quad_area(world);
    const double span_x = high.x - low.x, span_y = high.y - low.y;
    const double gsd = std::max(std::sqrt(area / quad_area(image)), std::max(span_x, span_y) / (max_side - 1));
    if (!(gsd > 0) || !std::isfinite(gsd)) {
        return std::nullopt;
    }
    const auto dimension = [gsd](double span) {
        return std::min(max_side, static_cast<int>(std::floor(span / gsd + 1e-7)) + 1);
    };
    Raster raster{inverse(image_to_world, world[0]), low, gsd, dimension(span_x), dimension(span_y), {}};
    if (!raster.world_to_anchor.project(world[0])) {
        return std::nullopt;
    }
    raster.anchor.resize(static_cast<std::size_t>(raster.width) * raster.height);
    for (int y = 0; y < raster.height; ++y) {
        for (int x = 0; x < raster.width; ++x) {
            const auto position = raster.world(x, y);
            if (!inside_quad(position, world, 1e-8 * area)) {
                continue;
            }
            const auto projected = raster.world_to_anchor.project(position);
            if (projected && contains_pixel(mask, *projected) &&
                pixel(mask, static_cast<int>(std::lround(projected->x)), static_cast<int>(std::lround(projected->y)))) {
                raster.anchor[y * raster.width + x] = projected;
            }
        }
    }
    return raster;
}

bool usable_pose(const std::optional<SimilarityPose>& pose) {
    return !pose || (std::isfinite(pose->a) && std::isfinite(pose->b) && std::isfinite(pose->tx) &&
        std::isfinite(pose->ty) && std::hypot(pose->a, pose->b) > 0);
}

Point apply_pose(Point point, const SimilarityPose& pose) {
    return {pose.a * point.x - pose.b * point.y + pose.tx, pose.b * point.x + pose.a * point.y + pose.ty};
}

std::uint8_t bilinear_pixel(ImageView image, Point point) {
    const double x = std::clamp(point.x, 0.0, static_cast<double>(image.width - 1));
    const double y = std::clamp(point.y, 0.0, static_cast<double>(image.height - 1));
    const int x0 = static_cast<int>(x), y0 = static_cast<int>(y);
    const int x1 = std::min(x0 + 1, image.width - 1), y1 = std::min(y0 + 1, image.height - 1);
    const double dx = x - x0, dy = y - y0;
    const double top = (1 - dx) * pixel(image, x0, y0) + dx * pixel(image, x1, y0);
    const double bottom = (1 - dx) * pixel(image, x0, y1) + dx * pixel(image, x1, y1);
    return static_cast<std::uint8_t>(std::lround((1 - dy) * top + dy * bottom));
}

RectifiedFrame rectify(const Raster& raster, const OrthoFrame* entry) {
    const int stride = raster.width + 1;
    RectifiedFrame result{{}, std::vector<int>(static_cast<std::size_t>(stride) * (raster.height + 1)),
                           raster.width, raster.height};
    if (entry) {
        result.pixels.resize(raster.anchor.size());
    }
    for (int y = 0; y < raster.height; ++y) {
        int count = 0;
        for (int x = 0; x < raster.width; ++x) {
            const auto& position = raster.anchor[y * raster.width + x];
            if (position) {
                if (!entry) {
                    ++count;
                } else {
                    const auto sample = entry->anchor_to_frame ? apply_pose(*position, *entry->anchor_to_frame) : *position;
                    if (contains_pixel(entry->frame.y8, sample)) {
                        result.pixels[y * raster.width + x] = bilinear_pixel(entry->frame.y8, sample);
                        ++count;
                    }
                }
            }
            result.integral[(y + 1) * stride + x + 1] = result.integral[y * stride + x + 1] + count;
        }
    }
    return result;
}

std::int64_t typical_dt(std::vector<std::int64_t>& differences) {
    if (differences.empty()) {
        return 0;
    }
    std::sort(differences.begin(), differences.end());
    return differences[(differences.size() - 1) / 2];
}

std::int64_t cadence(const OrthoInput& input, const MatchConfig& config, std::size_t first) {
    std::vector<std::int64_t> differences;
    for (std::size_t i = first + 1; i < input.frames.size(); ++i) {
        const auto dt = check_timing(input.frames[i - 1].frame, input.frames[i].frame, config);
        if (dt.reason == Reason::OK || dt.reason == Reason::TIME_TOO_SHORT) {
            differences.push_back(dt.dt_ns);
        }
    }
    return typical_dt(differences);
}

Reason continuous_step(const OrthoFrame& a, const OrthoFrame& b, std::int64_t expected_dt,
                       const std::optional<ImageView>& static_mask, const MatchConfig& config) {
    const auto timing = check_timing(a.frame, b.frame, config);
    if (timing.reason != Reason::OK && timing.reason != Reason::TIME_TOO_SHORT) {
        return timing.reason;
    }
    if (timing.dt_ns > expected_dt * cadence_ratio) {
        return Reason::TIME_GAP;
    }
    if (timing.dt_ns < expected_dt / cadence_ratio) {
        return Reason::TIME_TOO_SHORT;
    }
    if (!usable_pose(a.anchor_to_frame) || !usable_pose(b.anchor_to_frame)) {
        return Reason::STATIC_REFERENCE_UNRELIABLE;
    }
    if (static_mask && !a.anchor_to_frame && !b.anchor_to_frame) {
        return verify_static_reference(a.frame, b.frame, *static_mask, config);
    }
    return Reason::OK;
}

Ensemble make_ensemble(const OrthoInput& input, const MatchConfig& config, std::size_t first,
                       std::size_t lag, std::int64_t max_interval) {
    Ensemble ensemble;
    std::vector<std::int64_t> differences;
    for (std::size_t i = first + lag; i < input.frames.size(); ++i) {
        const auto timing = check_timing(input.frames[i - lag].frame, input.frames[i].frame, config);
        if (timing.reason == Reason::OK && timing.dt_ns <= max_interval) {
            ensemble.pairs.push_back({i - lag - first, i - first, timing.dt_ns});
            differences.push_back(timing.dt_ns);
        }
    }
    ensemble.dt_ns = typical_dt(differences);
    return ensemble;
}

double interpolated_score(const std::vector<double>& scores, const RectifiedFrame& target,
                          int x, int y, int half, int radius, double dx, double dy) {
    const int x0 = static_cast<int>(std::floor(dx)), y0 = static_cast<int>(std::floor(dy));
    const double fraction_x = dx - x0, fraction_y = dy - y0;
    const int x1 = fraction_x > 1e-9 ? x0 + 1 : x0, y1 = fraction_y > 1e-9 ? y0 + 1 : y0;
    if (x0 < -radius || x1 > radius || y0 < -radius || y1 > radius ||
        !target.contains_water(x + x0, y + y0, half) || !target.contains_water(x + x1, y + y0, half) ||
        !target.contains_water(x + x0, y + y1, half) || !target.contains_water(x + x1, y + y1, half)) {
        return missing_score;
    }
    const int side = 2 * radius + 1;
    const auto at = [&](int px, int py) { return scores[(py + radius) * side + px + radius]; };
    const double top = (1 - fraction_x) * at(x0, y0) + fraction_x * at(x1, y0);
    const double bottom = (1 - fraction_x) * at(x0, y1) + fraction_x * at(x1, y1);
    return (1 - fraction_y) * top + fraction_y * bottom;
}

Match ensemble_match(const std::vector<RectifiedFrame>& frames, const Ensemble& ensemble,
                     int x, int y, const MatchConfig& config, std::optional<Point> reversed_shift = std::nullopt) {
    const int radius = config.search_radius_px, half = config.window_px / 2;
    const int side = 2 * radius + 1;
    Match match;
    std::vector<double> averaged(static_cast<std::size_t>(side) * side, 0);
    std::vector<int> support(averaged.size());
    int count = 0, texture_count = 0;
    double texture = 0;
    for (const auto& pair : ensemble.pairs) {
        const auto& a = frames[reversed_shift ? pair.second : pair.first];
        const auto& b = frames[reversed_shift ? pair.first : pair.second];
        const double scale = static_cast<double>(pair.dt_ns) / ensemble.dt_ns;
        const int cx = x + (reversed_shift ? static_cast<int>(std::lround(reversed_shift->x * scale)) : 0);
        const int cy = y + (reversed_shift ? static_cast<int>(std::lround(reversed_shift->y * scale)) : 0);
        const int fit_radius = std::min({64, cx - half, cy - half, a.width - cx - half, a.height - cy - half});
        if (fit_radius < 2 || !a.contains_water(cx, cy, half)) {
            continue;
        }
        const int local_radius = std::min(fit_radius, static_cast<int>(std::ceil(radius * std::min(scale, 64.0))));
        const auto response = ncc_response(a.image(), b.image(), cx, cy, local_radius, config);
        if (response.texture_std) {
            ++texture_count;
            texture += *response.texture_std;
        }
        if (response.scores.empty()) {
            continue;
        }
        ++count;
        for (int dy = -radius; dy <= radius; ++dy) {
            for (int dx = -radius; dx <= radius; ++dx) {
                const int index = (dy + radius) * side + dx + radius;
                const double score = interpolated_score(response.scores, b, cx, cy, half, local_radius, dx * scale, dy * scale);
                if (score != missing_score) {
                    averaged[index] += score;
                    ++support[index];
                }
            }
        }
    }
    if (count < 2) {
        match.reason = texture_count ? Reason::LOW_TEXTURE : Reason::OUTSIDE_ROI;
    } else {
        const int min_support = std::max(2, (3 * count + 3) / 4);
        for (std::size_t i = 0; i < averaged.size(); ++i) {
            averaged[i] = support[i] < min_support ? missing_score : std::clamp(averaged[i] / support[i], -1.0, 1.0);
        }
        match = match_response(averaged, radius, config);
        if (match.reason == Reason::OK) {
            const int dx = static_cast<int>(std::lround(match.shift.x));
            const int dy = static_cast<int>(std::lround(match.shift.y));
            count = support[(dy + radius) * side + dx + radius];
        }
    }
    if (texture_count) {
        match.diagnostics.texture_std = texture / texture_count;
    }
    match.diagnostics.temporal_support = count;
    match.diagnostics.match_dt_ns = ensemble.dt_ns;
    return match;
}

Match checked_match(const std::vector<RectifiedFrame>& frames, const Ensemble& ensemble,
                    int x, int y, const MatchConfig& config) {
    auto forward = ensemble_match(frames, ensemble, x, y, config);
    if (forward.reason != Reason::OK) {
        return forward;
    }
    const auto backward = ensemble_match(frames, ensemble, x, y, config, forward.shift);
    const double residual = std::hypot(backward.shift.x + forward.shift.x, backward.shift.y + forward.shift.y);
    if (backward.reason == Reason::OK) {
        forward.diagnostics.fb_error_px = residual;
    }
    if (backward.reason != Reason::OK || residual > config.max_fb_error_px) {
        forward.reason = Reason::FB_FAIL;
    }
    forward.diagnostics.temporal_support = std::min(forward.diagnostics.temporal_support, backward.diagnostics.temporal_support);
    return forward;
}

void fill_velocity(CellResult& cell, const Raster& raster, const Match& match, int x, int y, std::int64_t output_dt_ns) {
    const auto match_dt_ns = *match.diagnostics.match_dt_ns;
    const double ratio = static_cast<double>(output_dt_ns) / match_dt_ns;
    const double meter_per_second = raster.gsd / (match_dt_ns / 1e9);
    const auto projected = raster.world_to_anchor.project(raster.world(x + ratio * match.shift.x, y + ratio * match.shift.y));
    if (!projected) {
        cell.reason = Reason::PROJECTION_INVALID;
        return;
    }
    cell.displacement_px = Point{projected->x - cell.position_px.x, projected->y - cell.position_px.y};
    cell.velocity_m_s = Point{match.shift.x * meter_per_second, match.shift.y * meter_per_second};
    cell.pixel_valid = true;
    cell.metric_valid = true;
    cell.confidence = std::clamp(*match.diagnostics.ncc, 0.0, 1.0);
    if (std::hypot(cell.velocity_m_s->x, cell.velocity_m_s->y) >= 0.05) {
        const double angle = std::atan2(cell.velocity_m_s->y, cell.velocity_m_s->x) * (180 / std::acos(-1.0));
        cell.direction_deg = std::fmod(angle + 360, 360);
    }
}

double speed(Point v) { return std::hypot(v.x, v.y); }

double ptv_median(std::vector<double>& values) {
    std::sort(values.begin(),values.end());
    return (values[(values.size()-1)/2]+values[values.size()/2])/2;
}

std::optional<Point> nearby_ptv(const std::vector<PtvCell>& tracks, int rows, int cols, int row, int col, int radius) {
    std::vector<double> xs,ys;
    for (int r=std::max(0,row-radius); r<=std::min(rows-1,row+radius); ++r) {
        for (int c=std::max(0,col-radius); c<=std::min(cols-1,col+radius); ++c) {
            if ((r-row)*(r-row)+(c-col)*(c-col)>radius*radius) continue;
            const auto& t=tracks[r*cols+c];
            if (!t.moving_tracks || t.coherence<.65 || speed(t.velocity)<.15) continue;
            xs.push_back(t.velocity.x); ys.push_back(t.velocity.y);
        }
    }
    if (xs.size()<2) return std::nullopt;
    const Point reference{ptv_median(xs),ptv_median(ys)};
    return speed(reference)>=.15 ? std::optional(reference) : std::nullopt;
}

bool coherent_with_ptv(Point velocity, const std::optional<Point>& reference) {
    if (!reference) return speed(velocity)>=.15;
    const auto r=*reference;
    const double projected=(velocity.x*r.x+velocity.y*r.y)/speed(r);
    return projected>=.80*speed(r);
}

void assign_ptv(CellResult& cell, const Raster& raster, const PtvCell& track, Point velocity,
                std::int64_t dt_ns, VectorSource source) {
    const double dt=dt_ns/1e9;
    const auto p=*cell.position_m;
    const auto end=raster.world_to_anchor.project({p.x+velocity.x*dt,p.y+velocity.y*dt});
    if (!end) return;
    if (source != VectorSource::fused) cell.diagnostics = {};
    cell.reason=Reason::OK;
    cell.source=source;
    cell.ptv_tracks=track.tracks;
    cell.velocity_m_s=velocity;
    cell.displacement_px=Point{end->x-cell.position_px.x,end->y-cell.position_px.y};
    cell.pixel_valid=cell.metric_valid=true;
    cell.confidence=std::clamp(1-track.fb_error/2,.0,1.0);
    cell.diagnostics.temporal_support=track.steps;
    cell.diagnostics.fb_error_px=track.fb_error;
    cell.diagnostics.match_dt_ns=dt_ns;
    cell.direction_deg.reset();
    if (speed(velocity) >= .05) {
        const double angle=std::atan2(velocity.y,velocity.x)*180/std::acos(-1.0);
        cell.direction_deg=std::fmod(angle+360,360);
    }
}

void apply_nmt(PairResult& result, double epsilon, FlowField& field) {
    const auto outliers = normalized_median_outliers(field, epsilon);
    for (auto& cell : result.cells) {
        const auto index = static_cast<std::size_t>(cell.row) * field.columns + cell.column;
        if (outliers[index]) {
            cell.reason = Reason::NMT_OUTLIER;
            cell.pixel_valid = cell.metric_valid = false;
            cell.velocity_m_s.reset();
            cell.displacement_px.reset();
            cell.direction_deg.reset();
            cell.confidence.reset();
            field.velocities[index].reset();
        }
    }
}

}  // namespace

void analyze_ortho_sequence(const OrthoInput& input, const MatchConfig& config, PairResult& result) {
    validate_match_config(config);
    if (input.frames.size() < 2) {
        throw std::invalid_argument("An orthorectified sequence needs at least two frames");
    }
    const auto valid = [&](ImageView image) {
        return valid_image(image) && image.width == input.water_mask.width && image.height == input.water_mask.height;
    };
    const bool ptv = is_ptv_profile(config.profile);
    const bool piv = config.profile != MatchProfile::ortho_klt_ptv_v1;
    const std::size_t max_window = ptv ? 15 : window_frames;
    const auto first_considered = input.frames.size() > max_window ? input.frames.size() - max_window : 0;
    if (!valid(input.water_mask) || (input.static_mask && !valid(*input.static_mask)) ||
        !std::all_of(input.frames.begin() + first_considered, input.frames.end(),
            [&](const OrthoFrame& entry) { return valid(entry.frame.y8); })) {
        throw std::invalid_argument("Invalid image view or inconsistent dimensions");
    }
    result = {};
    if (ptv) {
        result.ptv.emplace();
        result.ptv->profile=ptv_profile_name(config.profile);
    }
    const auto& latest = input.frames.back().frame;
    const auto& previous = input.frames[input.frames.size() - 2].frame;
    const auto timing = check_timing(previous, latest, config);
    result.from_id = previous.id;
    result.to_id = latest.id;
    result.dt_ns = timing.dt_ns;
    const auto calibration = input.calibration ? calibrate(*input.calibration, input.water_mask.width, input.water_mask.height)
        : CalibrationResult{Reason::CAL_UNVERIFIED, std::nullopt};
    if (!calibration.image_to_world) {
        result.reason = timing.reason != Reason::OK ? timing.reason : calibration.reason;
        result.flags.push_back(calibration.reason);
        result.flow_regime = analyze_flow_regime({}, {}, input.water_depth_m);
        return;
    }
    const auto raster = build_raster(*calibration.image_to_world, *input.calibration, input.water_mask);
    if (!raster) {
        result.reason = Reason::CAL_DEGENERATE;
        result.flow_regime = analyze_flow_regime({}, {}, input.water_depth_m);
        return;
    }

    const int step = ptv ? std::min(config.grid_step_px,14) : config.grid_step_px;
    auto piv_config=config;
    if (ptv) {
        piv_config.window_px=std::min(config.window_px,16);
        piv_config.search_radius_px=std::min(config.search_radius_px,8);
        piv_config.min_texture_std=std::min(config.min_texture_std,5.);
    }
    result.gsd_m_per_px = raster->gsd;
    result.grid_spacing_m = raster->gsd * step;
    const auto nominal_dt = cadence(input, config, first_considered);
    auto first = input.frames.size() - 1;
    while (first > first_considered) {
        const auto reason = continuous_step(input.frames[first - 1], input.frames[first], nominal_dt,
                                            input.static_mask, config);
        if (reason != Reason::OK) {
            if (first == input.frames.size() - 1) {
                result.reason = reason;
            } else {
                result.flags.push_back(reason);
            }
            break;
        }
        --first;
    }
    if (ptv) {
        while (first+1 < input.frames.size() && latest.timestamp_ns-input.frames[first].frame.timestamp_ns > 1'200'000'000) ++first;
    }
    const auto piv_first = std::max(first,input.frames.size()-std::min(window_frames,input.frames.size()));
    Ensemble fast, slow;
    std::size_t fast_lag = 1;
    if (piv && result.reason == Reason::OK) {
        for (; fast_lag < input.frames.size() - piv_first; ++fast_lag) {
            fast = make_ensemble(input, config, piv_first, fast_lag, config.max_dt_ns);
            if (fast.pairs.size() >= 2) {
                break;
            }
        }
        if (fast.pairs.size() < 2) {
            if (!ptv) result.reason = timing.reason == Reason::TIME_TOO_SHORT ? timing.reason : Reason::SINGLE_PAIR_LOW_CONFIDENCE;
        } else {
            result.ensemble_reference_dt_ns = fast.dt_ns;
            result.ensemble_pair_count = static_cast<int>(fast.pairs.size());
            const auto max_lag = std::min<std::size_t>(4, input.frames.size() - piv_first - 1);
            for (auto lag = max_lag; lag > fast_lag; --lag) {
                auto candidate = make_ensemble(input, config, piv_first, lag, max_slow_dt_ns);
                if (candidate.pairs.size() >= 2 && candidate.dt_ns > fast.dt_ns * 1.5) {
                    slow = std::move(candidate);
                    break;
                }
            }
        }
    }
    std::vector<RectifiedFrame> frames;
    if (result.reason == Reason::OK) {
        for (std::size_t i = first; i < input.frames.size(); ++i) {
            frames.push_back(rectify(*raster, &input.frames[i]));
        }
    }
    if (ptv && input.frames.size()-first < 3 && result.reason == Reason::OK) {
        result.reason = Reason::SINGLE_PAIR_LOW_CONFIDENCE;
    }
    std::vector<PtvCell> tracks;
    if (ptv && result.reason == Reason::OK) {
        std::vector<PtvImage> images;
        for (std::size_t i=0; i<frames.size(); ++i) {
            images.push_back({&frames[i].pixels,&frames[i].integral,
                (input.frames[first+i].frame.timestamp_ns-input.frames[first].frame.timestamp_ns)/1e9});
        }
        const auto short_first=images.size()-std::min(images.size(),window_frames);
        tracks=track_ptv({images.begin()+short_first,images.end()},raster->width,raster->height,step,raster->gsd);
        result.ptv->frames_tracked=static_cast<int>(images.size()-short_first);
        if (short_first) {
            int fast_cells=0, occupied=0;
            for (const auto& cell : tracks) if (cell.moving_tracks) {
                ++occupied;
                fast_cells+=speed(cell.velocity)>=.15;
            }
            if (fast_cells*2 <= occupied) {
                tracks=track_ptv(images,raster->width,raster->height,step,raster->gsd);
                result.ptv->frames_tracked=static_cast<int>(images.size());
            }
        }
    }
    if (ptv && piv && fast.pairs.size()>=2) {
        // Widen coherent, resolved motion. A wider peak merges slow bank and main flow
        // when the median interframe travel is still in the subpixel regime.
        std::vector<double> speeds;
        Point direction{};
        for (const auto& t : tracks) {
            const double v=speed(t.velocity);
            if (!t.moving_tracks || t.coherence<.65 || v<.15) continue;
            speeds.push_back(v);
            direction.x+=t.velocity.x/v;
            direction.y+=t.velocity.y/v;
        }
        const double resolved_speed=slow_trigger_px*raster->gsd/(fast.dt_ns/1e9);
        if (speeds.size()>=6 && speed(direction)>=.85*speeds.size() &&
            ptv_median(speeds)>=std::max(.50,resolved_speed)) {
            piv_config.window_px=std::min(config.window_px,24);
            piv_config.search_radius_px=std::min(config.search_radius_px,12);
        }
    }
    const int half=piv_config.window_px/2;
    std::vector<RectifiedFrame> piv_frames(frames.empty() ? frames.end() : frames.begin()+piv_first-first,frames.end());
    const auto mask = rectify(*raster, nullptr);
    for (int y = step, row = 0; y <= raster->height - step; y += step, ++row) {
        for (int x = step, column = 0; x <= raster->width - step; x += step, ++column) {
            CellResult cell;
            cell.row = row;
            cell.column = column;
            cell.position_m = raster->world(x, y);
            const auto anchor = raster->world_to_anchor.project(*cell.position_m);
            cell.position_px = anchor.value_or(Point{});
            cell.eligible = anchor && mask.contains_water(x, y, ptv ? std::min(half, 5) : half);
            if (!cell.eligible) {
                cell.reason = Reason::OUTSIDE_ROI;
            } else if (result.reason != Reason::OK) {
                cell.reason = result.reason;
            } else if (piv && fast.pairs.size() >= 2) {
                auto match = checked_match(piv_frames, fast, x, y, piv_config);
                if (!slow.pairs.empty() && match.reason == Reason::OK && std::hypot(match.shift.x, match.shift.y) < slow_trigger_px) {
                    const auto candidate = checked_match(piv_frames, slow, x, y, piv_config);
                    if (candidate.reason == Reason::OK) {
                        const double scale = static_cast<double>(fast.dt_ns) / slow.dt_ns;
                        if (std::hypot(scale * candidate.shift.x - match.shift.x, scale * candidate.shift.y - match.shift.y) <= slow_trigger_px) {
                            match = candidate;
                        }
                    }
                }
                cell.reason = match.reason;
                cell.diagnostics = match.diagnostics;
                if (match.reason == Reason::OK) {
                    fill_velocity(cell, *raster, match, x, y, result.dt_ns);
                }
            } else {
                cell.reason = Reason::LOW_TEXTURE;
            }
            result.cells.push_back(std::move(cell));
        }
    }
    if (ptv && !tracks.empty()) {
        int near_zero=0, piv_valid=0, piv_slow=0, eligible=0, motion_cells=0, coherent_slow_cells=0, fast_motion=0;
        Point direction{}, slow_direction{};
        int shared_cells=0, slower_piv=0;
        std::vector<double> motion_speeds, track_x, track_y;
        for (std::size_t i=0; i<result.cells.size(); ++i) {
            const auto& cell=result.cells[i];
            if (!cell.eligible) continue;
            ++eligible;
            if (cell.velocity_m_s) {
                ++piv_valid;
                near_zero+=speed(*cell.velocity_m_s)<=.03;
                piv_slow+=speed(*cell.velocity_m_s)<.15;
            }
            const auto& t=tracks[i];
            const double magnitude=speed(t.velocity);
            if (t.moving_tracks && t.coherence >= .65 && magnitude >= .015) {
                if (magnitude >= .06) {
                    fast_motion+=magnitude>=.15;
                    ++motion_cells;
                    direction.x+=t.velocity.x/magnitude;
                    direction.y+=t.velocity.y/magnitude;
                    motion_speeds.push_back(magnitude);
                    if (magnitude>=.15) {
                        track_x.push_back(t.velocity.x);
                        track_y.push_back(t.velocity.y);
                    }
                    if (cell.velocity_m_s && magnitude>=.20 && t.straightness>=.85) {
                        const auto q=*cell.velocity_m_s;
                        ++shared_cells;
                        slower_piv+=speed(q)<.15 || q.x*t.velocity.x+q.y*t.velocity.y<.60*magnitude*magnitude;
                    }
                } else if (t.steps >= 5) {
                    ++coherent_slow_cells;
                    slow_direction.x+=t.velocity.x/magnitude;
                    slow_direction.y+=t.velocity.y/magnitude;
                }
            }
        }
        const bool slow_flow=coherent_slow_cells>=std::max(4,int(std::ceil(.15*eligible))) &&
            speed(slow_direction)>=.70*coherent_slow_cells;
        const bool protect=piv_valid>=4 && near_zero>=.8*piv_valid && !slow_flow &&
            (motion_cells<.15*eligible || speed(direction)<.50*motion_cells);
        result.ptv->static_reflection_protected=protect;
        const bool enough_motion=fast_motion>=std::max(6,int(std::ceil(.08*eligible)));
        const bool half_lock=enough_motion && speed(direction)>=.85*motion_cells &&
            ptv_median(motion_speeds)>=.50 &&
            ((piv_valid>0 && piv_slow>=.15*piv_valid) || (shared_cells>=4 && slower_piv>=.25*shared_cells));
        const bool recover_bed=piv && !protect && fast.pairs.size()>=2 && enough_motion &&
            (half_lock || (speed(direction)>=.70*motion_cells &&
                (piv_valid<.35*eligible || piv_slow>=.40*piv_valid)));
        std::optional<Point> field_reference;
        if (recover_bed && half_lock) {
            const Point reference{ptv_median(track_x),ptv_median(track_y)};
            if (speed(reference)>=.15) field_reference=reference;
        }
        if (recover_bed) {
            std::vector<PtvImage> images;
            for (const auto& frame : piv_frames) images.push_back({&frame.pixels,&frame.integral,0});
            auto foreground=temporal_residual(images);
            for (std::size_t i=0; i<piv_frames.size(); ++i) piv_frames[i].pixels=std::move(foreground[i]);
        }
        const int cols=(raster->width-step)/step, rows=(raster->height-step)/step;
        for (std::size_t i=0; i<result.cells.size(); ++i) {
            auto& cell=result.cells[i];
            if (!cell.eligible) continue;
            const auto& t=tracks[i];
            auto q=cell.velocity_m_s;
            const double magnitude=speed(t.velocity);
            const bool strong_track=t.moving_tracks>=1 && t.steps>=4 && t.straightness>=.85 &&
                t.coherence>=.65 && magnitude>=.15;
            const bool rescue=q && !protect && strong_track &&
                (speed(*q)<.15 || speed(*q)<.60*magnitude);
            auto reference=recover_bed ? nearby_ptv(tracks,rows,cols,cell.row,cell.column,half_lock?4:2) : std::nullopt;
            if (!reference) reference=field_reference;
            if (recover_bed && !rescue && (!q || !coherent_with_ptv(*q,reference))) {
                const int x=(cell.column+1)*step,y=(cell.row+1)*step;
                const auto match=checked_match(piv_frames,fast,x,y,piv_config);
                if (match.reason==Reason::OK) {
                    const double scale=raster->gsd/(fast.dt_ns/1e9);
                    const Point v{match.shift.x*scale,match.shift.y*scale};
                    if (coherent_with_ptv(v,reference) &&
                        (v.x*direction.x+v.y*direction.y)>=.65*speed(v)*speed(direction)) {
                        cell.reason=Reason::OK;
                        cell.diagnostics=match.diagnostics;
                        fill_velocity(cell,*raster,match,x,y,result.dt_ns);
                        q=cell.velocity_m_s;
                    }
                }
            }
            if (recover_bed && !rescue && q && !coherent_with_ptv(*q,reference) &&
                !(t.moving_tracks && t.steps>=5 && magnitude>=.015 && magnitude<.15 && t.coherence>=.70)) {
                // The foreground has coherent movement, but this correlation peak stayed on the bed.
                cell.velocity_m_s.reset();
                cell.displacement_px.reset();
                cell.direction_deg.reset();
                cell.confidence.reset();
                cell.pixel_valid=cell.metric_valid=false;
                cell.reason=Reason::TEMPORAL_DISAGREEMENT;
                q.reset();
            }
            if (q) cell.source=VectorSource::piv_only;
            if (!t.tracks || (protect && magnitude>.03) ||
                (recover_bed && magnitude<.15 && !(t.moving_tracks && t.steps>=5 && t.coherence>=.70))) continue;
            if (!q || rescue) {
                assign_ptv(cell,*raster,t,t.velocity,result.dt_ns,rescue ? VectorSource::bedlock_rescued : VectorSource::ptv_only);
            } else if (!(protect && speed(*q)<=.03)) {
                const bool lagging=half_lock && speed(*q)<.85*magnitude;
                const double w=strong_track ? std::min(.80,(lagging ? .65 : .50)+.10*t.tracks)
                                            : std::min(.70,.35+.10*t.tracks);
                assign_ptv(cell,*raster,t,{w*t.velocity.x+(1-w)*q->x,w*t.velocity.y+(1-w)*q->y},
                           result.dt_ns,VectorSource::fused);
            }
        }
    }
    auto field = flow_field_from_result(result);
    if (result.ensemble_reference_dt_ns || (ptv && nominal_dt > 0)) {
        const auto dt=result.ensemble_reference_dt_ns.value_or(nominal_dt);
        apply_nmt(result, 0.1 * raster->gsd / (dt / 1e9), field);
    }
    result.summary = summarize(result.cells, config.min_coverage);
    if (result.ptv) {
        auto& quality=*result.ptv;
        Point sum{};
        double total=0;
        int below=0;
        for (const auto& c : result.cells) if (c.metric_valid && c.velocity_m_s && c.source) {
            ++quality.source_counts[static_cast<int>(*c.source)];
            const auto v=*c.velocity_m_s;
            total+=speed(v); below+=speed(v)<.15;
            sum.x+=v.x; sum.y+=v.y;
        }
        quality.bedlock_ratio=result.summary.metric_valid_cells ? double(below)/result.summary.metric_valid_cells : 0;
        quality.direction_consistency=total>0 ? std::min(1.,speed(sum)/total) : 0;
        if (result.summary.median_speed_m_s &&
            low_consistency_bedlock(*result.summary.median_speed_m_s,quality.bedlock_ratio,quality.direction_consistency)) {
            quality.bedlock_withheld=true;
            result.summary.median_speed_m_s.reset();
            result.summary.reason=Reason::INSUFFICIENT_COVERAGE;
        }
    }
    const std::vector<FlowField> empty_history;
    result.flow_regime = analyze_flow_regime(field, result.flags.empty() ? input.regime_history : empty_history,
                                            input.water_depth_m, result.summary.median_speed_m_s);
}

}  // namespace flow
