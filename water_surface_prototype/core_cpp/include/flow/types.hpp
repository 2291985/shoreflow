#pragma once

#include "flow/reason.hpp"

#include <array>
#include <cstddef>
#include <cstdint>
#include <optional>
#include <string_view>
#include <vector>

namespace flow {

struct Point {
    double x = 0.0;
    double y = 0.0;
};

struct ImageView {
    const std::uint8_t* data = nullptr;
    std::size_t size_bytes = 0;
    int width = 0;
    int height = 0;
    std::size_t row_stride = 0;
    std::size_t pixel_stride = 1;
};

struct FrameView {
    ImageView y8;
    std::uint32_t id = 0;
    std::int64_t timestamp_ns = 0;
    std::string_view time_domain;
};

struct ControlPoint {
    Point image_px;
    Point world_m;
};

struct Calibration {
    // Point labels correspond to origin, positive X, positive X/Y, positive Y.
    std::array<ControlPoint, 4> controls;
    bool water_plane_confirmed = false;
};

enum class MatchProfile {
    legacy, ncc_robust_v2, ortho_ensemble_nmt_v1, ortho_klt_ptv_v1, ortho_ptv_piv_hybrid_v1
};

constexpr bool is_ptv_profile(MatchProfile profile) {
    return profile == MatchProfile::ortho_klt_ptv_v1 || profile == MatchProfile::ortho_ptv_piv_hybrid_v1;
}

constexpr bool is_ortho_profile(MatchProfile profile) {
    return profile == MatchProfile::ortho_ensemble_nmt_v1 || is_ptv_profile(profile);
}

constexpr std::string_view ptv_profile_name(MatchProfile profile) {
    return profile == MatchProfile::ortho_klt_ptv_v1 ? "ortho_klt_ptv_v1" : "ortho_ptv_piv_hybrid_v1";
}

enum class VectorSource { ptv_only, piv_only, fused, bedlock_rescued };

struct PtvSummary {
    std::array<int, 4> source_counts{};
    int frames_tracked = 0;
    double bedlock_ratio = 0;
    double direction_consistency = 0;
    bool static_reflection_protected = false;
    bool bedlock_withheld = false;
    std::string_view profile;
};

struct MatchConfig {
    int grid_step_px = 24;
    int window_px = 16;
    int search_radius_px = 8;
    std::int64_t min_dt_ns = 18'000'000;
    std::int64_t max_dt_ns = 300'000'000;
    double min_texture_std = 6.0;
    double min_ncc = 0.65;
    double min_peak_gap = 0.025;
    double max_fb_error_px = 1.5;
    double max_static_motion_px = 0.75;
    double min_coverage = 0.4;
    MatchProfile profile = MatchProfile::legacy;
};

struct CellDiagnostics {
    std::optional<double> texture_std;
    std::optional<double> ncc;
    std::optional<double> peak_gap;
    std::optional<double> fb_error_px;
    int temporal_support = 0;
    std::optional<std::int64_t> match_dt_ns;
};

struct CellResult {
    int row = 0;
    int column = 0;
    Point position_px;
    bool eligible = false;
    bool pixel_valid = false;
    bool metric_valid = false;
    std::optional<Point> displacement_px;
    std::optional<Point> position_m;
    std::optional<Point> velocity_m_s;
    std::optional<double> direction_deg;
    std::optional<double> confidence;
    CellDiagnostics diagnostics;
    Reason reason = Reason::OK;
    std::vector<Reason> flags;
    std::optional<VectorSource> source;
    int ptv_tracks = 0;
};

struct Summary {
    int eligible_cells = 0;
    int pixel_valid_cells = 0;
    int metric_valid_cells = 0;
    double pixel_coverage = 0.0;
    double metric_coverage = 0.0;
    std::optional<double> median_speed_m_s;
    Reason reason = Reason::INSUFFICIENT_COVERAGE;
};

enum class SurfaceRegime { mainstream, recirculation, vortex, stagnant };
enum class HydraulicRegime { subcritical, critical, supercritical };

struct FlowRegimeCell {
    int row = 0;
    int column = 0;
    std::optional<SurfaceRegime> regime;
    std::optional<double> vorticity_s_inv;
    std::optional<double> divergence_s_inv;
    std::optional<double> q_rot_s_inv2;
    int rotation = 0;
};

struct FlowRegimeResult {
    std::optional<SurfaceRegime> dominant_regime;
    std::string_view label;
    std::array<double, 4> fractions{};
    std::optional<double> direction_consistency;
    std::optional<double> turbulence_intensity;
    int vortex_count = 0;
    std::optional<double> convergence_fraction;
    std::optional<double> divergence_fraction;
    std::optional<double> water_depth_m;
    std::optional<double> froude_number;
    std::optional<HydraulicRegime> hydraulic_regime;
    std::vector<FlowRegimeCell> cells;
};

struct PairResult {
    std::uint32_t from_id = 0;
    std::uint32_t to_id = 0;
    std::int64_t dt_ns = 0;
    Reason reason = Reason::OK;
    std::vector<Reason> flags;
    std::vector<CellResult> cells;
    Summary summary;
    std::optional<FlowRegimeResult> flow_regime;
    std::optional<double> gsd_m_per_px;
    std::optional<double> grid_spacing_m;
    std::optional<std::int64_t> ensemble_reference_dt_ns;
    int ensemble_pair_count = 0;
    std::optional<PtvSummary> ptv;
};

}  // namespace flow
