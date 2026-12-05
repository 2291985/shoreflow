#include "flow/flow_regime.hpp"

#include <algorithm>
#include <cmath>
#include <iostream>
#include <stdexcept>

namespace {

using namespace flow;

void require(bool condition, const char* message) {
    if (!condition) {
        throw std::runtime_error(message);
    }
}

bool near(const std::optional<double>& result, double expected) {
    return result && std::abs(*result - expected) <= 1e-12;
}

template <typename Field>
FlowField make_field(Field velocity) {
    FlowField field{7, 7, 0.2, {}};
    for (int row = 0; row < field.rows; ++row) {
        for (int column = 0; column < field.columns; ++column) {
            field.velocities.push_back(velocity(row, column));
        }
    }
    return field;
}

void check_uniform() {
    const auto uniform = make_field([](int, int) { return Point{1, 0}; });
    const auto slow = make_field([](int, int) { return Point{0.8, 0}; });
    const auto fast = make_field([](int, int) { return Point{1.2, 0}; });
    const auto result = analyze_flow_regime(uniform, {slow, fast});
    require(result.dominant_regime == SurfaceRegime::mainstream && result.fractions[0] == 1, "Uniform flow classification");
    require(near(result.direction_consistency, 1), "Uniform direction consistency");
    require(near(result.turbulence_intensity, std::sqrt(0.08 / 3)), "Analytic turbulence intensity");
    require(near(result.cells[0].vorticity_s_inv, 0) && near(result.cells[0].divergence_s_inv, 0) &&
            near(result.cells[0].q_rot_s_inv2, 0), "One-sided orthogonal derivative at a corner");
    require(!analyze_flow_regime(uniform, {slow}).turbulence_intensity, "TI requires three samples");
    auto gap = uniform;
    gap.velocities[7].reset();
    const auto missing = analyze_flow_regime(gap).cells[0];
    require(!missing.vorticity_s_inv && !missing.divergence_s_inv && !missing.q_rot_s_inv2, "Do not invent a missing gradient");
    require(missing.regime == SurfaceRegime::mainstream, "Missing gradient does not erase valid velocity");
}

void check_regimes() {
    const auto rotation = make_field([](int row, int column) { return Point{-(row - 3) * 0.4, (column - 3) * 0.4}; });
    const auto vortex = analyze_flow_regime(rotation);
    require(vortex.dominant_regime == SurfaceRegime::vortex && vortex.vortex_count == 48, "Vortex classification");
    require(vortex.cells[0].rotation == 1 && near(vortex.cells[0].vorticity_s_inv, 4) &&
        near(vortex.cells[0].q_rot_s_inv2, 4) && near(vortex.cells[0].divergence_s_inv, 0), "Rigid rotation gradient");
    require(vortex.cells[24].regime == SurfaceRegime::stagnant, "Quiescent vortex center priority");
    const auto clockwise = make_field([](int row, int column) { return Point{(row - 3) * 0.4, -(column - 3) * 0.4}; });
    require(analyze_flow_regime(clockwise).cells[0].rotation == -1, "Clockwise sign");
    const auto shear = make_field([](int row, int) { return Point{1 + row * 0.18, 0}; });
    const auto strain = analyze_flow_regime(shear);
    require(strain.vortex_count == 0 && near(strain.cells[24].q_rot_s_inv2, 0), "Pure wall shear is not a vortex");
    const auto recirculating = make_field([](int row, int) { return Point{row < 2 ? -0.5 : 1.3, 0}; });
    const auto recirculation = analyze_flow_regime(recirculating);
    require(recirculation.dominant_regime == SurfaceRegime::recirculation &&
        std::abs(recirculation.fractions[1] - 2.0 / 7) < 1e-12, "Recirculation fractions");
    const auto still = make_field([](int, int) { return Point{}; });
    const auto stagnant = analyze_flow_regime(still);
    require(stagnant.dominant_regime == SurfaceRegime::stagnant && stagnant.fractions[3] == 1 &&
        near(stagnant.direction_consistency, 0), "Stagnant classification");
    const auto expanding = make_field([](int row, int column) { return Point{(column - 3) * 0.2, (row - 3) * 0.2}; });
    const auto divergence = analyze_flow_regime(expanding);
    require(near(divergence.cells[0].divergence_s_inv, 2) && near(divergence.divergence_fraction, 1) &&
        near(divergence.convergence_fraction, 0), "Divergence diagnostics");
}

void check_froude() {
    const auto field = make_field([](int, int) { return Point{1, 0}; });
    const double depth = 0.6;
    const double divisor = std::sqrt(9.81 * depth);
    for (const auto& test : {std::pair{0.89, HydraulicRegime::subcritical},
                            std::pair{0.90, HydraulicRegime::critical},
                            std::pair{1.10, HydraulicRegime::critical},
                            std::pair{1.11, HydraulicRegime::supercritical}}) {
        const auto result = analyze_flow_regime(field, {}, depth, test.first * divisor);
        require(near(result.froude_number, test.first) && result.hydraulic_regime == test.second, "Froude boundary/value");
    }
    for (const auto& bad_depth : {std::optional<double>{}, std::optional{0.0}, std::optional{-1.0}}) {
        const auto result = analyze_flow_regime(field, {}, bad_depth, 1);
        require(!result.water_depth_m && !result.froude_number && !result.hydraulic_regime, "Missing or invalid depth");
    }
    const auto withdrawn = analyze_flow_regime(field, {}, depth, {});
    require(near(withdrawn.water_depth_m, depth) && !withdrawn.froude_number && !withdrawn.hydraulic_regime,
        "Withdrawn speed cannot report Froude classification");
}

void check_nmt() {
    auto field = make_field([](int, int) { return Point{1, 0.2}; });
    field.velocities[24] = Point{1.3, -3};
    const auto rejected = normalized_median_outliers(field, 0.1);
    require(rejected[24] && std::count(rejected.begin(), rejected.end(), true) == 1, "Reject only isolated spike");
    const auto shear = make_field([](int row, int) { return Point{1 + row * 0.18, 0}; });
    const auto otherwise = normalized_median_outliers(shear, 0.1);
    require(std::none_of(otherwise.begin(), otherwise.end(), [](bool value) { return value; }), "Smooth shear preserved");
    FlowField insufficient{3, 3, 0.2, {Point{1, 0}, {}, {}, {}, Point{1, 50}, {}, {}, Point{1, 0}, Point{1, 0}}};
    require(!normalized_median_outliers(insufficient, 0.1)[4], "NMT requires four neighbors");
}

}  // namespace

int main() {
    try {
        check_uniform();
        check_regimes();
        check_froude();
        check_nmt();
    } catch (const std::exception& error) {
        std::cerr << error.what() << '\n';
        return 1;
    }
}
