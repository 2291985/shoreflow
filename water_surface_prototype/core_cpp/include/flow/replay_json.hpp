#pragma once

#include "flow/engine.hpp"

#include <nlohmann/json.hpp>

#include <chrono>
#include <deque>
#include <filesystem>
#include <fstream>
#include <iostream>
#include <stdexcept>
#include <string>

// Desktop adapters only. The core library and Android paths do not depend on JSON.
namespace flow::replay {

using nlohmann::json;
using Bytes = std::vector<std::uint8_t>;
namespace fs = std::filesystem;

inline Bytes read_image(const fs::path& root, const json& reference, int width, int height) {
    const auto name = reference.at("file").get<std::string>();
    std::ifstream file(root / fs::u8path(name), std::ios::binary | std::ios::ate);
    const auto size = static_cast<std::uint64_t>(width) * height;
    if (!file || static_cast<std::uint64_t>(file.tellg()) != size) {
        throw std::runtime_error("Incorrect file length for " + name);
    }
    Bytes bytes(static_cast<std::size_t>(size));
    file.seekg(0);
    file.read(reinterpret_cast<char*>(bytes.data()), static_cast<std::streamsize>(bytes.size()));
    if (!file) {
        throw std::runtime_error("Incomplete frame data");
    }
    return bytes;
}

inline ImageView view(const Bytes& bytes, int width, int height) {
    return {bytes.data(), bytes.size(), width, height, static_cast<std::size_t>(width), 1};
}

inline Point read_point(const json& point) {
    return {point.at(0).get<double>(), point.at(1).get<double>()};
}

inline MatchConfig read_config(const json& data) {
    MatchConfig config{data.at("grid_step_px").get<int>(), data.at("window_px").get<int>(),
        data.at("search_radius_px").get<int>(), data.at("min_dt_ns").get<std::int64_t>(),
        data.at("max_dt_ns").get<std::int64_t>(), data.at("min_texture_std").get<double>(),
        data.at("min_ncc").get<double>(), data.at("min_peak_gap").get<double>(),
        data.at("max_fb_error_px").get<double>(), data.at("max_static_motion_px").get<double>(),
        data.at("min_coverage").get<double>()};
    const auto version = data.value("version", std::string{});
    if (version == "ncc_robust_v2") {
        config.profile = MatchProfile::ncc_robust_v2;
    } else if (version == "ortho_ensemble_nmt_v1") {
        config.profile = MatchProfile::ortho_ensemble_nmt_v1;
    } else if (version == "ortho_klt_ptv_v1") {
        config.profile = MatchProfile::ortho_klt_ptv_v1;
    } else if (version == "ortho_ptv_piv_hybrid_v1") {
        config.profile = MatchProfile::ortho_ptv_piv_hybrid_v1;
    }
    return config;
}

inline std::optional<Calibration> read_calibration(const json& data) {
    if (data.is_null()) {
        return std::nullopt;
    }
    Calibration calibration;
    calibration.water_plane_confirmed = data.at("water_plane_confirmed").get<bool>();
    const auto& points = data.at("control_points");
    for (std::size_t i = 0; i < calibration.controls.size(); ++i) {
        const auto& point = points.at(i);
        calibration.controls[i] = {read_point(point.at("image_px")), read_point(point.at("world_m"))};
    }
    return calibration;
}

inline std::optional<double> read_optional_number(const json& data, const char* key) {
    const auto item = data.find(key);
    return item == data.end() || item->is_null() ? std::nullopt : std::optional(item->get<double>());
}

template <typename T>
json optional(const std::optional<T>& value) {
    return value ? json(*value) : json(nullptr);
}

inline json optional(const std::optional<Point>& value) {
    return value ? json::array({value->x, value->y}) : json(nullptr);
}

inline json diagnostics(const CellDiagnostics& value) {
    auto output = json{
        {"texture_std", optional(value.texture_std)}, {"ncc", optional(value.ncc)},
        {"peak_gap", optional(value.peak_gap)}, {"fb_error_px", optional(value.fb_error_px)},
        {"temporal_support", value.temporal_support},
    };
    if (value.match_dt_ns) {
        output["match_dt_ns"] = *value.match_dt_ns;
    }
    return output;
}

inline json regime_json(const FlowRegimeResult& value) {
    constexpr const char* regime_names[] = {"mainstream", "recirculation", "vortex", "stagnant"};
    constexpr const char* hydraulic_names[] = {"subcritical", "critical", "supercritical"};
    const auto regime_name = [&](std::optional<SurfaceRegime> regime) -> json {
        return regime ? json(regime_names[static_cast<int>(*regime)]) : json(nullptr);
    };
    auto fractions = json::object();
    for (std::size_t i = 0; i < value.fractions.size(); ++i) {
        fractions[regime_names[i]] = value.fractions[i];
    }
    auto cells = json::array();
    for (const auto& cell : value.cells) {
        cells.push_back({{"row", cell.row}, {"column", cell.column}, {"regime", regime_name(cell.regime)},
            {"vorticity_s_inv", optional(cell.vorticity_s_inv)}, {"divergence_s_inv", optional(cell.divergence_s_inv)},
            {"q_rot_s_inv2", optional(cell.q_rot_s_inv2)}, {"rotation", cell.rotation}});
    }
    return {{"dominant_regime", regime_name(value.dominant_regime)},
        {"label", value.label.empty() ? json(nullptr) : json(value.label)},
        {"fractions", std::move(fractions)}, {"direction_consistency", optional(value.direction_consistency)},
        {"turbulence_intensity", optional(value.turbulence_intensity)}, {"vortex_count", value.vortex_count},
        {"divergence_fractions", {{"convergence", optional(value.convergence_fraction)},
            {"divergence", optional(value.divergence_fraction)}}},
        {"water_depth_m", optional(value.water_depth_m)}, {"froude_number", optional(value.froude_number)},
        {"hydraulic_regime", value.hydraulic_regime ? json(hydraulic_names[static_cast<int>(*value.hydraulic_regime)]) : json(nullptr)},
        {"cells", std::move(cells)}};
}

inline json pair_json(const PairResult& result) {
    auto cells = json::array();
    for (const auto& cell : result.cells) {
        cells.push_back({
            {"row", cell.row}, {"column", cell.column}, {"position_px", {cell.position_px.x, cell.position_px.y}},
            {"eligible", cell.eligible}, {"pixel_valid", cell.pixel_valid}, {"metric_valid", cell.metric_valid},
            {"displacement_px", optional(cell.displacement_px)}, {"position_m", optional(cell.position_m)},
            {"velocity_m_s", optional(cell.velocity_m_s)}, {"direction_deg", optional(cell.direction_deg)},
            {"confidence", optional(cell.confidence)}, {"diagnostics", diagnostics(cell.diagnostics)},
            {"reason", cell.reason}, {"flags", cell.flags},
        });
    }
    const auto& summary = result.summary;
    auto output = json{
        {"frame_pair", {{"from_id", result.from_id}, {"to_id", result.to_id}, {"dt_ns", result.dt_ns},
                        {"reason", result.reason}, {"flags", result.flags}}},
        {"cells", std::move(cells)},
        {"summary", {{"eligible_cells", summary.eligible_cells}, {"pixel_valid_cells", summary.pixel_valid_cells},
                      {"metric_valid_cells", summary.metric_valid_cells}, {"pixel_coverage", summary.pixel_coverage},
                      {"metric_coverage", summary.metric_coverage}, {"median_speed_m_s", optional(summary.median_speed_m_s)},
                      {"reason", summary.reason}}},
    };
    if (result.flow_regime) {
        output["flow_regime"] = regime_json(*result.flow_regime);
        output["gsd_m_per_px"] = optional(result.gsd_m_per_px);
        output["grid_spacing_m"] = optional(result.grid_spacing_m);
        output["ensemble_reference_dt_ns"] = optional(result.ensemble_reference_dt_ns);
        output["ensemble_pair_count"] = result.ensemble_pair_count;
    }
    if (result.ptv) {
        const auto& ptv = *result.ptv;
        const auto& c = ptv.source_counts;
        output["measurement_profile"] = ptv.profile;
        output["source_breakdown"] = {{"ptv_only",c[0]}, {"piv_only",c[1]}, {"fused",c[2]}, {"bedlock_rescued",c[3]}};
        output["ptv_quality"] = {{"frames_tracked",ptv.frames_tracked}, {"bedlock_ratio",ptv.bedlock_ratio},
            {"direction_consistency",ptv.direction_consistency}, {"static_reflection_protected",ptv.static_reflection_protected},
            {"bedlock_withheld",ptv.bedlock_withheld}, {"measurement_state",measurement_state(summary.median_speed_m_s)}};
    }
    return output;
}

inline FlowField read_field(int rows, int columns, double spacing, const json& velocities) {
    if (!velocities.is_array()) {
        throw std::runtime_error("Expected a row-major velocity array");
    }
    FlowField field{rows, columns, spacing, {}};
    for (const auto& value : velocities) {
        field.velocities.push_back(value.is_null() ? std::nullopt : std::optional(read_point(value)));
    }
    return field;
}

inline json analyze_field(const json& doc) {
    const int rows = doc.at("rows").get<int>();
    const int columns = doc.at("columns").get<int>();
    const double spacing = doc.at("spacing_m").get<double>();
    const auto field = read_field(rows, columns, spacing, doc.at("velocities"));
    std::vector<FlowField> history;
    for (const auto& values : doc.value("history", json::array())) {
        history.push_back(read_field(rows, columns, spacing, values));
    }
    return regime_json(analyze_flow_regime(field, history, read_optional_number(doc, "water_depth_m"),
                                           read_optional_number(doc, "speed_m_s")));
}

inline std::optional<SimilarityPose> read_pose(const json& data) {
    const auto value = data.find("anchor_to_frame");
    if (value == data.end() || value->is_null()) {
        return std::nullopt;
    }
    return SimilarityPose{value->at(0).get<double>(), value->at(1).get<double>(),
                          value->at(2).get<double>(), value->at(3).get<double>()};
}

inline void replay_ortho(const json& doc, const fs::path& root, bool pose_checked, bool final_only, std::string_view build_id) {
    if (doc.at("schema_version") != 1) {
        throw std::runtime_error("Unsupported replay schema version");
    }
    const int w = doc.at("geometry").at("width").get<int>();
    const int h = doc.at("geometry").at("height").get<int>();
    if (w <= 0 || h <= 0 || w > 8192 || h > 8192) {
        throw std::runtime_error("Unsupported replay dimensions");
    }
    const auto config = read_config(doc.at("algorithm"));
    if (!is_ortho_profile(config.profile)) {
        throw std::runtime_error("Set algorithm.version to an orthorectified profile");
    }
    const auto& frames = doc.at("frames");
    if (!frames.is_array() || frames.size() < 2) {
        throw std::runtime_error("A replay needs at least two frames");
    }
    const auto water = read_image(root, doc.at("roi").at("water_mask_y8"), w, h);
    const auto ground = pose_checked ? Bytes{} : read_image(root, doc.at("roi").at("static_mask_y8"), w, h);
    const auto domain = doc.at("timing").at("domain_id").get<std::string>();
    OrthoInput input;
    input.water_mask = view(water, w, h);
    input.calibration = read_calibration(doc.at("calibration"));
    input.water_depth_m = read_optional_number(doc, "water_depth_m");
    if (!pose_checked) {
        input.static_mask = view(ground, w, h);
    }
    const auto& algorithm = doc.at("algorithm");
    if (!input.water_depth_m) {
        input.water_depth_m = read_optional_number(algorithm, "water_depth_m");
    }
    const std::size_t frame_window = is_ptv_profile(config.profile) ? 15 : 7;
    constexpr std::size_t preceding_fields = 4;
    std::deque<Bytes> images;
    PairResult result;
    SteadyFlow steady;
    const auto first = final_only && frames.size() > frame_window ? frames.size() - frame_window : 0;
    for (auto i = first; i < frames.size(); ++i) {
        if (images.size() == frame_window) {
            input.frames.erase(input.frames.begin());
            images.pop_front();
        }
        const auto& entry = frames.at(i);
        images.push_back(read_image(root, entry.at("y8"), w, h));
        auto frame = FrameView{view(images.back(), w, h), entry.at("id").get<std::uint32_t>(),
            entry.at("timestamp_ns").get<std::int64_t>(), domain};
        input.frames.push_back({frame, read_pose(entry)});
        if (input.frames.size() < 2 || (final_only && i + 1 != frames.size())) {
            continue;
        }
        const auto start = std::chrono::steady_clock::now();
        analyze_ortho_sequence(input, config, result);
        const auto elapsed = std::chrono::duration<double, std::milli>(std::chrono::steady_clock::now() - start).count();
        if (result.reason != Reason::OK || !result.flags.empty()) {
            input.regime_history.clear();
        }
        if (result.reason == Reason::OK && result.summary.median_speed_m_s) {
            if (input.regime_history.size() == preceding_fields) {
                input.regime_history.erase(input.regime_history.begin());
            }
            input.regime_history.push_back(flow_field_from_result(result));
        }
        auto output = pair_json(result);
        output["processing_ms"] = elapsed;
        output["build_id"] = build_id;
        if (result.ptv && !final_only) {
            steady.append(result);
            if (i+1==frames.size()) {
                const auto s=steady.finish(config.min_coverage);
                output["steady_summary"]={{"frames_sampled",s.frames_sampled},{"min_cell_support",s.min_cell_support},
                    {"supported_cells",s.supported_cells},{"coverage_ratio",s.coverage},{"speed_m_s",optional(s.speed_m_s)},
                    {"bedlock_ratio",s.bedlock_ratio},{"direction_consistency",s.direction_consistency},
                    {"bedlock_withheld",s.bedlock_withheld},{"measurement_state",measurement_state(s.speed_m_s)}};
            }
        }
        std::cout << output.dump() << '\n';
    }
}

}  // namespace flow::replay
