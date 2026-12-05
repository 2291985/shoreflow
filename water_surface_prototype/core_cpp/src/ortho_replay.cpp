#include "flow/replay_json.hpp"

int main(int argc, char** argv) {
    using namespace flow::replay;
    try {
        if (argc == 3 && std::string_view(argv[1]) == "--flow-regime") {
            std::ifstream input(argv[2]);
            std::cout << analyze_field(json::parse(input)).dump() << '\n';
            return 0;
        }
        if (argc >= 2 && argc <= 4) {
            bool pose_checked = false, final_only = false;
            for (int i = 2; i < argc; ++i) {
                const std::string_view option = argv[i];
                if (option == "--pose-checked") {
                    pose_checked = true;
                } else if (option == "--final-only") {
                    final_only = true;
                } else {
                    throw std::runtime_error("Unknown option");
                }
            }
            const auto path = fs::path(argv[1]);
            std::ifstream input(path);
            replay_ortho(json::parse(input), path.parent_path(), pose_checked, final_only, FLOW_BUILD_ID);
            return 0;
        }
    } catch (const std::exception& error) {
        std::cerr << error.what() << '\n';
        return 1;
    }
    std::cerr << "Usage: flow_ortho_replay session.json [--pose-checked] [--final-only]\n"
              << "       flow_ortho_replay --flow-regime field.json\n";
    return 2;
}
