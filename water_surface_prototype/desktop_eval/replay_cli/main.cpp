#include "flow/ncc.hpp"
#include "flow/replay_json.hpp"

namespace {

using flow::replay::json;
namespace fs = std::filesystem;

struct Options {
    bool window = false;
    bool pose_checked = false;
    bool timing = false;
    bool final_only = false;
};

void replay(const fs::path& path, const Options& options) {
    std::ifstream file(path);
    const auto doc = json::parse(file);
    if (doc.at("schema_version") != 1) {
        throw std::runtime_error("Unsupported replay schema version");
    }
    const auto root = path.parent_path();
    const auto config = flow::replay::read_config(doc.at("algorithm"));
    if (flow::is_ortho_profile(config.profile)) {
        if (options.window) {
            throw std::invalid_argument("Orthorectified ensembles are not single-window pair diagnostics");
        }
        flow::replay::replay_ortho(doc, root, options.pose_checked, options.final_only, FLOW_BUILD_ID);
        return;
    }
    const int w = doc.at("geometry").at("width").get<int>();
    const int h = doc.at("geometry").at("height").get<int>();
    if (w <= 0 || h <= 0 || w > 8192 || h > 8192) {
        throw std::runtime_error("Unsupported replay dimensions");
    }
    const auto& frames = doc.at("frames");
    if (!frames.is_array() || frames.size() < 2) {
        throw std::runtime_error("A replay needs at least two frames");
    }
    auto image = [&](std::size_t index) {
        return flow::replay::read_image(root, frames[index].at("y8"), w, h);
    };
    auto first_index = options.final_only ? frames.size() - 2 : 0;
    auto first = image(first_index);
    if (options.window) {
        const auto second = image(1);
        const auto& window = doc.at("diagnostic_window");
        const auto match = flow::match_ncc(flow::replay::view(first, w, h), flow::replay::view(second, w, h),
            window.at("x").get<int>(), window.at("y").get<int>(), window.at("radius").get<int>(), config);
        const auto displacement = match.reason == flow::Reason::OK ? std::optional(match.shift) : std::nullopt;
        std::cout << json{{"displacement_px", flow::replay::optional(displacement)}, {"reason", match.reason},
                          {"diagnostics", flow::replay::diagnostics(match.diagnostics)}}.dump() << '\n';
        return;
    }
    const auto water = flow::replay::read_image(root, doc.at("roi").at("water_mask_y8"), w, h);
    const auto ground = flow::replay::read_image(root, doc.at("roi").at("static_mask_y8"), w, h);
    const auto calibration = flow::replay::read_calibration(doc.at("calibration"));
    const auto domain = doc.at("timing").at("domain_id").get<std::string>();
    const auto frame = [&](std::size_t index, const flow::replay::Bytes& data) {
        const auto& entry = frames[index];
        return flow::FrameView{flow::replay::view(data, w, h), entry.at("id").get<std::uint32_t>(),
                               entry.at("timestamp_ns").get<std::int64_t>(), domain};
    };
    flow::PairResult result;
    for (std::size_t i = first_index + 1; i < frames.size(); ++i) {
        auto second = image(i);
        const flow::PairInput input{frame(i - 1, first), frame(i, second), flow::replay::view(water, w, h),
                                    flow::replay::view(ground, w, h), calibration};
        const auto analyze = options.pose_checked ? flow::analyze_pose_checked_pair : flow::analyze_pair;
        const auto started = std::chrono::steady_clock::now();
        analyze(input, config, result);
        const auto elapsed = std::chrono::duration<double, std::milli>(std::chrono::steady_clock::now() - started);
        auto output = flow::replay::pair_json(result);
        if (options.timing) {
            output["processing_ms"] = elapsed.count();
        }
        output["build_id"] = FLOW_BUILD_ID;
        std::cout << output.dump() << '\n';
        first = std::move(second);
    }
}

}  // namespace

int main(int argc, char** argv) {
    Options options;
    bool valid = argc >= 2;
    for (int i = 2; i < argc; ++i) {
        const std::string_view flag = argv[i];
        if (flag == "--window" && !options.window) {
            options.window = true;
        } else if (flag == "--pose-checked" && !options.pose_checked) {
            options.pose_checked = true;
        } else if (flag == "--timing" && !options.timing) {
            options.timing = true;
        } else if (flag == "--final-only" && !options.final_only) {
            options.final_only = true;
        } else {
            valid = false;
        }
    }
    if (!valid || (options.window && (options.final_only || options.pose_checked || options.timing))) {
        std::cerr << "Usage: flow_replay session.json [--window | [--pose-checked] [--timing] [--final-only]]\n";
        return 2;
    }
    try {
        replay(argv[1], options);
    } catch (const std::exception& error) {
        std::cerr << error.what() << '\n';
        return 1;
    }
}
