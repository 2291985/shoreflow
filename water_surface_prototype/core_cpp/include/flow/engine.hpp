#pragma once

#include "flow/types.hpp"
#include "flow/flow_regime.hpp"

#include <map>
#include <utility>

namespace flow {

struct PairInput {
    FrameView first;
    FrameView second;
    ImageView water_mask;
    ImageView static_mask;
    std::optional<Calibration> calibration;
};

struct SimilarityPose {
    // Maps an anchor pixel to a frame pixel: (a*x-b*y+tx, b*x+a*y+ty).
    double a = 1;
    double b = 0;
    double tx = 0;
    double ty = 0;
};

struct OrthoFrame {
    FrameView frame;
    // Unset means the caller has already registered the frame to the anchor.
    std::optional<SimilarityPose> anchor_to_frame;
};

struct OrthoInput {
    std::vector<OrthoFrame> frames;
    ImageView water_mask;
    std::optional<Calibration> calibration;
    std::optional<double> water_depth_m;
    std::vector<FlowField> regime_history;
    // Optional legacy dry-bank quality check for frames with no supplied pose.
    std::optional<ImageView> static_mask;
};

// Process the latest seven frames, or up to fifteen for slow-flow PTV. The caller retains all frame buffers
// and supplies depth/history only for the current station and calibration.
void analyze_ortho_sequence(const OrthoInput& input, const MatchConfig& config, PairResult& result);

struct SteadySummary {
    int frames_sampled = 0;
    int min_cell_support = 2;
    int supported_cells = 0;
    double coverage = 0;
    double bedlock_ratio = 0;
    double direction_consistency = 0;
    std::optional<double> speed_m_s;
    bool bedlock_withheld = false;
};

constexpr double near_zero_speed_m_s = .03;

inline bool low_consistency_bedlock(double speed, double bedlock_ratio, double direction_consistency) {
    return speed > near_zero_speed_m_s && bedlock_ratio >= .70 && direction_consistency < .50;
}

inline std::string_view measurement_state(std::optional<double> speed) {
    if (!speed) return "UNABLE_TO_MEASURE_WITHHELD";
    return *speed <= near_zero_speed_m_s ? "MEASURED_NEAR_ZERO" : "MEASURED_FLOW";
}

// Collect a steady capture from one station and one unchanged calibration.
class SteadyFlow {
public:
    void append(const PairResult& sample);
    SteadySummary finish(double min_coverage) const;

private:
    std::map<std::pair<int,int>,std::vector<Point>> cells_;
    int frames_sampled_ = 0;
    int pose_ok_ = 0;
    int eligible_ = 0;
    double bedlock_sum_ = 0;
    bool camera_changed_ = false;
};

// The caller retains ownership of all input views until this function returns.
// The implementation clears previous measurements when reusing the result.
void analyze_pair(const PairInput& input, const MatchConfig& config, PairResult& result);

// For frames whose motion and calibration pose have been checked by the caller.
// Timing, ROI, matching and projection checks still run in the core.
void analyze_pose_checked_pair(const PairInput& input, const MatchConfig& config, PairResult& result);

}  // namespace flow
