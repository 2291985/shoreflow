#include <jni.h>
#include "flow/engine.hpp"

#include <array>
#include <chrono>
#include <cmath>
#include <iomanip>
#include <limits>
#include <locale>
#include <sstream>
#include <stdexcept>
#include <string>

namespace {

flow::ImageView image(JNIEnv* env, jobject buffer, int width, int height, int row, int pixel) {
    if (!buffer || width < 1 || width > 4096 || height < 1 || height > 4096 || pixel < 1 || row < 1 ||
        static_cast<int64_t>(width) * pixel > row)
        throw std::invalid_argument("invalid Y8 dimensions or strides");
    auto* bytes = static_cast<const std::uint8_t*>(env->GetDirectBufferAddress(buffer));
    const auto capacity = env->GetDirectBufferCapacity(buffer);
    const auto required = static_cast<int64_t>(height - 1) * row + static_cast<int64_t>(width) * pixel;
    if (!bytes || capacity < required || static_cast<uint64_t>(capacity) > std::numeric_limits<std::size_t>::max())
        throw std::invalid_argument("Y8 must be a sufficiently large direct ByteBuffer");
    return {bytes, static_cast<std::size_t>(capacity), width, height, static_cast<std::size_t>(row),
            static_cast<std::size_t>(pixel)};
}

template<class T, class A, std::size_t N, class Read>
std::array<T, N> array(JNIEnv* env, A input, Read read) {
    if (!input || env->GetArrayLength(input) != N) throw std::invalid_argument("invalid JNI array length");
    std::array<T, N> values{};
    (env->*read)(input, 0, N, values.data());
    if (env->ExceptionCheck()) throw std::runtime_error("JNI array read failed");
    return values;
}

struct Options {
    flow::MatchConfig config;
    std::optional<flow::Calibration> calibration;
    std::optional<double> depth;
};

Options options(JNIEnv* env, jlongArray counts, jdoubleArray thresholds, jdoubleArray points,
                jboolean confirmed, jdouble depth) {
    auto i = array<jlong, jlongArray, 6>(env, counts, &JNIEnv::GetLongArrayRegion);
    auto d = array<jdouble, jdoubleArray, 6>(env, thresholds, &JNIEnv::GetDoubleArrayRegion);
    for (double value : d) if (!std::isfinite(value)) throw std::invalid_argument("nonfinite threshold");
    if (i[0] < 1 || i[0] > 4096 || i[1] < 2 || i[1] > 64 || i[2] < 2 || i[2] > 64 ||
        i[3] < 1 || i[4] < i[3] || i[5] < 0 || i[5] > 4 ||
        d[0] <= 0 || d[1] < 0 || d[1] > 1 || d[2] <= 0 || d[3] <= 0 || d[4] <= 0 ||
        d[5] < 0 || d[5] > 1)
        throw std::invalid_argument("invalid match config");
    Options out;
    out.config = {static_cast<int>(i[0]), static_cast<int>(i[1]), static_cast<int>(i[2]), i[3], i[4],
                  d[0], d[1], d[2], d[3], d[4], d[5], static_cast<flow::MatchProfile>(i[5])};
    if (points) {
        auto p = array<jdouble, jdoubleArray, 16>(env, points, &JNIEnv::GetDoubleArrayRegion);
        for (double value : p) if (!std::isfinite(value)) throw std::invalid_argument("nonfinite GCP");
        out.calibration.emplace();
        out.calibration->water_plane_confirmed = confirmed;
        for (int n = 0; n < 4; ++n)
            out.calibration->controls[n] = {{p[4*n], p[4*n+1]}, {p[4*n+2], p[4*n+3]}};
    }
    if (depth > 0 && std::isfinite(depth)) out.depth = depth;
    return out;
}

std::string domain(JNIEnv* env, jstring input) {
    if (!input || env->GetStringUTFLength(input) < 1 || env->GetStringUTFLength(input) > 128)
        throw std::invalid_argument("invalid timestamp domain");
    const char* chars = env->GetStringUTFChars(input, nullptr);
    if (!chars) throw std::runtime_error("JNI string read failed");
    struct Release {
        JNIEnv* env;
        jstring input;
        const char* chars;
        ~Release() { env->ReleaseStringUTFChars(input, chars); }
    } release{env, input, chars};
    return chars;
}

flow::FrameView frame(flow::ImageView view, jlong id, jlong ns, const std::string& time_domain) {
    if (id < 0 || id > std::numeric_limits<int>::max() || ns < 0)
        throw std::invalid_argument("invalid frame ID or timestamp");
    return {view, static_cast<std::uint32_t>(id), ns, time_domain};
}

int code(flow::Reason reason) { return static_cast<int>(reason); }

void number(std::ostream& out, std::optional<double> value) {
    if (value && std::isfinite(*value)) out << *value;
    else out << "null";
}

void point(std::ostream& out, std::optional<flow::Point> value) {
    if (value) out << '[' << value->x << ',' << value->y << ']';
    else out << "null";
}

void flags(std::ostream& out, const std::vector<flow::Reason>& values) {
    out << '[';
    for (std::size_t i = 0; i < values.size(); ++i) {
        if (i) out << ',';
        out << code(values[i]);
    }
    out << ']';
}

std::string result_json(const flow::PairResult& result, double elapsed_ms) {
    std::ostringstream out;
    out.imbue(std::locale::classic());
    out << std::setprecision(17) << std::boolalpha
        << "{\"processing_ms\":" << elapsed_ms
        << ",\"frame_pair\":{\"from_id\":" << result.from_id << ",\"to_id\":" << result.to_id
        << ",\"dt_ns\":" << result.dt_ns << ",\"reason\":" << code(result.reason) << ",\"flags\":";
    flags(out, result.flags);
    out << "},\"cells\":[";
    for (std::size_t i = 0; i < result.cells.size(); ++i) {
        if (i) out << ',';
        const auto& c = result.cells[i];
        out << "{\"row\":" << c.row << ",\"column\":" << c.column << ",\"position_px\":";
        point(out, c.position_px);
        out << ",\"eligible\":" << c.eligible << ",\"pixel_valid\":" << c.pixel_valid
            << ",\"metric_valid\":" << c.metric_valid << ",\"displacement_px\":";
        point(out, c.displacement_px);
        out << ",\"position_m\":";
        point(out, c.position_m);
        out << ",\"velocity_m_s\":";
        point(out, c.velocity_m_s);
        out << ",\"direction_deg\":";
        number(out, c.direction_deg);
        out << ",\"confidence\":";
        number(out, c.confidence);
        out << ",\"diagnostics\":{\"texture_std\":";
        number(out, c.diagnostics.texture_std);
        out << ",\"ncc\":";
        number(out, c.diagnostics.ncc);
        out << ",\"peak_gap\":";
        number(out, c.diagnostics.peak_gap);
        out << ",\"fb_error_px\":";
        number(out, c.diagnostics.fb_error_px);
        out << ",\"temporal_support\":" << c.diagnostics.temporal_support << ",\"match_dt_ns\":";
        if (c.diagnostics.match_dt_ns) out << *c.diagnostics.match_dt_ns;
        else out << "null";
        out << "},\"reason\":" << code(c.reason) << ",\"flags\":";
        flags(out, c.flags);
        out << '}';
    }
    const auto& s = result.summary;
    out << "],\"summary\":{\"eligible_cells\":" << s.eligible_cells
        << ",\"pixel_valid_cells\":" << s.pixel_valid_cells << ",\"metric_valid_cells\":" << s.metric_valid_cells
        << ",\"pixel_coverage\":" << s.pixel_coverage << ",\"metric_coverage\":" << s.metric_coverage
        << ",\"reason\":" << code(s.reason) << ",\"median_speed_m_s\":";
    number(out, s.median_speed_m_s);
    out << "},\"ensemble_pair_count\":" << result.ensemble_pair_count << ",\"gsd_m_per_px\":";
    number(out, result.gsd_m_per_px);
    out << ",\"grid_spacing_m\":";
    number(out, result.grid_spacing_m);
    if (result.ptv) {
        const auto& quality = *result.ptv;
        const auto& c = quality.source_counts;
        out << ",\"measurement_profile\":\"" << quality.profile
            << "\",\"source_breakdown\":{\"ptv_only\":" << c[0] << ",\"piv_only\":" << c[1]
            << ",\"fused\":" << c[2] << ",\"bedlock_rescued\":" << c[3]
            << "},\"ptv_quality\":{\"frames_tracked\":" << quality.frames_tracked
            << ",\"bedlock_ratio\":" << quality.bedlock_ratio << ",\"direction_consistency\":" << quality.direction_consistency
            << ",\"static_reflection_protected\":" << (quality.static_reflection_protected ? "true" : "false")
            << ",\"bedlock_withheld\":" << (quality.bedlock_withheld ? "true" : "false")
            << ",\"measurement_state\":\"" << flow::measurement_state(s.median_speed_m_s) << "\"}";
    }
    out << '}';
    return out.str();
}

template<class Work>
jstring call(JNIEnv* env, Work work) {
    try {
        auto output = work();
        return env->NewStringUTF(output.c_str());
    } catch (const std::exception& error) {
        if (!env->ExceptionCheck()) {
            auto type = env->FindClass("java/lang/IllegalArgumentException");
            if (type) {
                env->ThrowNew(type, error.what());
                env->DeleteLocalRef(type);
            }
        }
        return nullptr;
    }
}

using Clock = std::chrono::steady_clock;
double elapsed(Clock::time_point start) {
    return std::chrono::duration<double, std::milli>(Clock::now() - start).count();
}

}  // namespace

extern "C" JNIEXPORT jstring JNICALL Java_org_waterflow_engine_FlowEngine_nativeAnalyzePair(
    JNIEnv* env, jobject, jobject first, jobject second, jint width, jint height,
    jint first_row, jint first_pixel, jint second_row, jint second_pixel,
    jlong first_id, jlong second_id, jlong first_ns, jlong second_ns, jstring time_domain,
    jobject water, jobject dry, jlongArray counts, jdoubleArray thresholds, jdoubleArray points,
    jboolean confirmed, jboolean pose_checked
) {
    return call(env, [&] {
        auto settings = options(env, counts, thresholds, points, confirmed, 0.0);
        auto domain_id = domain(env, time_domain);
        flow::PairInput input{
            frame(image(env, first, width, height, first_row, first_pixel), first_id, first_ns, domain_id),
            frame(image(env, second, width, height, second_row, second_pixel), second_id, second_ns, domain_id),
            image(env, water, width, height, width, 1), image(env, dry, width, height, width, 1),
            settings.calibration};
        flow::PairResult result;
        const auto start = Clock::now();
        if (pose_checked) flow::analyze_pose_checked_pair(input, settings.config, result);
        else flow::analyze_pair(input, settings.config, result);
        return result_json(result, elapsed(start));
    });
}

extern "C" JNIEXPORT jstring JNICALL Java_org_waterflow_engine_FlowEngine_nativeAnalyzeOrthoSequence(
    JNIEnv* env, jobject, jobjectArray buffers, jint width, jint height, jint row, jint pixel,
    jlongArray metadata, jstring time_domain, jobject water, jobject dry,
    jlongArray counts, jdoubleArray thresholds, jdoubleArray points, jboolean confirmed,
    jdoubleArray poses, jdouble depth
) {
    return call(env, [&] {
        const auto count = buffers ? env->GetArrayLength(buffers) : 0;
        auto settings = options(env, counts, thresholds, points, confirmed, depth);
        const int max_frames = flow::is_ptv_profile(settings.config.profile) ? 15 : 7;
        if (count < 2 || count > max_frames || !metadata || env->GetArrayLength(metadata) != 2 * count ||
            (poses && env->GetArrayLength(poses) != 4 * count))
            throw std::invalid_argument("invalid ortho frame count");
        auto domain_id = domain(env, time_domain);
        std::array<jlong, 30> ids_times{};
        std::array<jdouble, 60> pose_values{};
        env->GetLongArrayRegion(metadata, 0, 2 * count, ids_times.data());
        if (env->ExceptionCheck()) throw std::runtime_error("JNI metadata read failed");
        if (poses) {
            env->GetDoubleArrayRegion(poses, 0, 4 * count, pose_values.data());
            if (env->ExceptionCheck()) throw std::runtime_error("JNI pose read failed");
        }
        flow::OrthoInput input;
        input.water_mask = image(env, water, width, height, width, 1);
        if (dry) input.static_mask = image(env, dry, width, height, width, 1);
        if (!poses && !dry) throw std::invalid_argument("ortho input needs checked poses or a static mask");
        input.calibration = settings.calibration;
        input.water_depth_m = settings.depth;
        for (int i = 0; i < count; ++i) {
            auto buffer = env->GetObjectArrayElement(buffers, i);
            if (env->ExceptionCheck()) throw std::runtime_error("JNI buffer read failed");
            // The incoming object array roots the underlying buffers throughout the call.
            auto view = image(env, buffer, width, height, row, pixel);
            env->DeleteLocalRef(buffer);
            flow::OrthoFrame entry{frame(view, ids_times[2*i], ids_times[2*i+1], domain_id), {}};
            if (poses) {
                const auto* p = pose_values.data() + 4*i;
                for (int k = 0; k < 4; ++k)
                    if (!std::isfinite(p[k])) throw std::invalid_argument("nonfinite pose");
                entry.anchor_to_frame = flow::SimilarityPose{p[0], p[1], p[2], p[3]};
            }
            input.frames.push_back(entry);
        }
        flow::PairResult result;
        const auto start = Clock::now();
        flow::analyze_ortho_sequence(input, settings.config, result);
        return result_json(result, elapsed(start));
    });
}
