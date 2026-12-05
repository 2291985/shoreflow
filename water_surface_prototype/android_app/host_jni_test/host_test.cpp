#include "jni.h"
#include <nlohmann/json.hpp>
#include <cmath>
#include <fstream>
#include <iostream>
#include <iterator>
#include <stdexcept>

extern "C" jstring Java_org_waterflow_engine_FlowEngine_nativeAnalyzePair(
    JNIEnv*, jobject, jobject, jobject, jint, jint, jint, jint, jint, jint, jlong, jlong,
    jlong, jlong, jstring, jobject, jobject, jlongArray, jdoubleArray, jdoubleArray, jboolean, jboolean);
extern "C" jstring Java_org_waterflow_engine_FlowEngine_nativeAnalyzeOrthoSequence(
    JNIEnv*, jobject, jobjectArray, jint, jint, jint, jint, jlongArray, jstring, jobject, jobject,
    jlongArray, jdoubleArray, jdoubleArray, jboolean, jdoubleArray, jdouble);

using Json = nlohmann::json;
Json json_file(const std::string& path) {
    std::ifstream input(path);
    return Json::parse(input);
}
std::vector<std::uint8_t> bytes(const std::string& folder, const Json& ref) {
    std::ifstream input(folder + "/" + ref.at("file").get<std::string>(), std::ios::binary);
    if (!input) throw std::runtime_error("could not read Y8 file");
    return {std::istreambuf_iterator<char>(input), std::istreambuf_iterator<char>()};
}
void check(bool condition, const std::string& message) {
    if (!condition) throw std::runtime_error(message);
}

int code(const Json& reason) {
    if (reason.is_number()) return reason.get<int>();
    static const auto reasons = json_file("../../../../../../desktop_eval/contracts/reasons-v1.json");
    for (const auto& group : reasons.at("groups"))
        if (group.contains(reason.get<std::string>())) return group.at(reason.get<std::string>()).get<int>();
    throw std::runtime_error("unknown reason");
}

void error(const Json& left, const Json& right, double& max) {
    check(left.is_null() == right.is_null(), "numeric presence differs");
    if (left.is_number()) {
        const auto difference = std::abs(left.get<double>() - right.get<double>());
        check(std::isfinite(difference), "nonfinite error");
        max = std::max(max, difference);
    } else if (left.is_array()) {
        check(right.is_array() && left.size() == right.size(), "point shape differs");
        for (std::size_t i = 0; i < left.size(); ++i) error(left.at(i), right.at(i), max);
    }
}

void verify_case(const std::string& name) {
    const auto session = json_file(name + "/session.json");
    const auto expected = json_file(name + "/expected.json");
    const auto& config = session.at("algorithm");
    const auto& calibration = session.at("calibration");
    const auto& frames = session.at("frames");
    const auto& roi = session.at("roi");
    int width = session.at("geometry").at("width");
    int height = session.at("geometry").at("height");
    auto time_domain = session.at("timing").at("domain_id").get<std::string>();
    std::vector<jlong> counts;
    for (auto key : {"grid_step_px", "window_px", "search_radius_px", "min_dt_ns", "max_dt_ns"})
        counts.push_back(config.at(key).get<jlong>());
    counts.push_back(0);
    std::vector<double> thresholds;
    for (auto key : {"min_texture_std", "min_ncc", "min_peak_gap", "max_fb_error_px",
                    "max_static_motion_px", "min_coverage"})
        thresholds.push_back(config.at(key).get<double>());
    std::vector<double> points;
    for (const auto& entry : calibration.at("control_points"))
        for (auto key : {"image_px", "world_m"})
            for (const auto& value : entry.at(key)) points.push_back(value.get<double>());
    auto water = bytes(name, roi.at("water_mask_y8"));
    auto dry = bytes(name, roi.at("static_mask_y8"));
    Buffer water_buffer{water.data(), static_cast<jlong>(water.size())};
    Buffer dry_buffer{dry.data(), static_cast<jlong>(dry.size())};
    JNIEnv env;
    std::size_t cells = 0;
    double dx = 0, ncc = 0, speed = 0, total_ms = 0;
    for (std::size_t i = 1; i < frames.size(); ++i) {
        const auto& a = frames.at(i-1);
        const auto& b = frames.at(i);
        auto first = bytes(name, a.at("y8"));
        auto second = bytes(name, b.at("y8"));
        Buffer first_buffer{first.data(), static_cast<jlong>(first.size())};
        Buffer second_buffer{second.data(), static_cast<jlong>(second.size())};
        auto run = [&](bool pose_checked) {
            return Java_org_waterflow_engine_FlowEngine_nativeAnalyzePair(
                &env, nullptr, &first_buffer, &second_buffer, width, height, width, 1, width, 1,
                a.at("id"), b.at("id"), a.at("timestamp_ns"), b.at("timestamp_ns"), &time_domain,
                &water_buffer, &dry_buffer, &counts, &thresholds, &points,
                calibration.at("water_plane_confirmed").get<bool>(), pose_checked);
        };
        auto value = run(false);
        check(value != nullptr, env.error);
        const auto actual = Json::parse(*value);
        const auto& wanted = expected.at(i-1);
        for (auto key : {"from_id", "to_id", "dt_ns"})
            check(actual.at("frame_pair").at(key) == wanted.at("frame_pair").at(key), key);
        check(code(actual.at("frame_pair").at("reason")) == code(wanted.at("frame_pair").at("reason")), "pair reason");
        check(code(actual.at("summary").at("reason")) == code(wanted.at("summary").at("reason")), "summary reason");
        check(actual.at("cells").size() == wanted.at("cells").size(), "cell count");
        total_ms += actual.at("processing_ms").get<double>();
        for (std::size_t j = 0; j < actual.at("cells").size(); ++j) {
            const auto& left = wanted.at("cells").at(j);
            const auto& right = actual.at("cells").at(j);
            for (auto key : {"row", "column", "eligible", "pixel_valid", "metric_valid"})
                check(left.at(key) == right.at(key), key);
            check(code(left.at("reason")) == code(right.at("reason")), "cell reason");
            error(left.at("displacement_px"), right.at("displacement_px"), dx);
            error(left.at("diagnostics").at("ncc"), right.at("diagnostics").at("ncc"), ncc);
            error(left.at("velocity_m_s"), right.at("velocity_m_s"), speed);
            ++cells;
        }
        auto pose_checked = run(true);
        check(pose_checked != nullptr, env.error);
        check(Json::parse(*pose_checked).at("cells") == actual.at("cells"), "pose-checked golden cells differ");

        if (i == 1) {
            first_buffer.size -= 1;
            check(run(false) == nullptr && !env.error.empty(), "undersized Y8 accepted");
            env.error.clear();
            ++first_buffer.size;
            std::vector<jobject> buffers{&first_buffer, &second_buffer};
            std::vector<jlong> metadata{a.at("id"), a.at("timestamp_ns"), b.at("id"), b.at("timestamp_ns")};
            counts.back() = 2;
            std::vector<double> poses{1, 0, 0, 0, 1, 0, 0, 0};
            auto ortho = Java_org_waterflow_engine_FlowEngine_nativeAnalyzeOrthoSequence(
                &env, nullptr, &buffers, width, height, width, 1, &metadata, &time_domain,
                &water_buffer, &dry_buffer, &counts, &thresholds, &points, true, &poses, 0.0);
            check(ortho && Json::parse(*ortho).at("frame_pair").at("reason") == 308,
                  "ortho JNI path must withhold on a single interval");
            if (name == "right") {
                buffers.assign(15, &first_buffer);
                metadata.clear();
                poses.clear();
                for (int n = 0; n < 15; ++n) {
                    metadata.insert(metadata.end(), {n, n * 80'000'000ll});
                    poses.insert(poses.end(), {1, 0, 0, 0});
                }
                for (const auto& profile : {std::pair{3, "ortho_klt_ptv_v1"},
                                             std::pair{4, "ortho_ptv_piv_hybrid_v1"}}) {
                    counts.back() = profile.first;
                    const auto ptv = Java_org_waterflow_engine_FlowEngine_nativeAnalyzeOrthoSequence(
                        &env, nullptr, &buffers, width, height, width, 1, &metadata, &time_domain,
                        &water_buffer, &dry_buffer, &counts, &thresholds, &points, true, &poses, 0.0);
                    check(ptv && Json::parse(*ptv).at("measurement_profile") == profile.second,
                          "New JNI profile did not dispatch");
                    const auto summary = Json::parse(*ptv);
                    check(summary.at("ptv_quality").at("frames_tracked") == 15 &&
                          summary.at("source_breakdown").size() == 4, "Extended JNI capture provenance lost");
                }
            }
            counts.back() = 0;
        }
    }
    check(cells > 0 && dx <= .001 && ncc <= .00001 && speed <= .0001, "golden tolerance exceeded");
    std::cout << name << ": " << frames.size()-1 << " pairs, " << cells
              << " cells, max_dx_err_px=" << dx << " max_ncc_err=" << ncc
              << " max_speed_err_m_s=" << speed << " host_core_total_ms=" << total_ms << '\n';
}

int main() {
    try {
        verify_case("right");
        verify_case("known_velocity_vfr");
        std::cout << "JNI golden replay, undersized direct-buffer rejection, and pose/ortho/15-frame PTV dispatch passed\n";
    } catch (const std::exception& error) {
        std::cerr << error.what() << '\n';
        return 1;
    }
}
