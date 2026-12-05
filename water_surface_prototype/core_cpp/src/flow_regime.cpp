#include "flow/flow_regime.hpp"

#include <algorithm>
#include <cmath>
#include <stdexcept>

namespace flow {
namespace {

bool field_size_matches(const FlowField& field) {
    return field.rows >= 0 && field.columns >= 0 &&
        static_cast<std::size_t>(field.rows) * static_cast<std::size_t>(field.columns) == field.velocities.size();
}

std::size_t offset(const FlowField& field, int row, int column) {
    return static_cast<std::size_t>(row) * field.columns + column;
}

std::optional<Point> sample(const FlowField& field, int row, int column) {
    if (row < 0 || column < 0 || row >= field.rows || column >= field.columns) {
        return std::nullopt;
    }
    const auto& velocity = field.velocities[offset(field, row, column)];
    return velocity && std::isfinite(velocity->x) && std::isfinite(velocity->y) ? velocity : std::nullopt;
}

double median(std::vector<double>& values) {
    std::sort(values.begin(), values.end());
    return (values[(values.size() - 1) / 2] + values[values.size() / 2]) / 2;
}

std::optional<Point> derivative(const std::optional<Point>& lower, Point current,
                                const std::optional<Point>& upper, double spacing) {
    if (!lower && !upper) {
        return std::nullopt;
    }
    const auto a = lower.value_or(current);
    const auto b = upper.value_or(current);
    const double distance = (lower && upper) ? 2 * spacing : spacing;
    return Point{(b.x - a.x) / distance, (b.y - a.y) / distance};
}

std::optional<double> fluctuation(const std::vector<const FlowField*>& history, int row, int column, Point current) {
    // Welford's update avoids subtracting nearly equal large mean squares.
    int count = 1;
    Point mean = current;
    double sum_square = 0;
    for (const auto* field : history) {
        if (const auto value = sample(*field, row, column)) {
            ++count;
            const Point delta{value->x - mean.x, value->y - mean.y};
            mean.x += delta.x / count;
            mean.y += delta.y / count;
            sum_square += delta.x * (value->x - mean.x) + delta.y * (value->y - mean.y);
        }
    }
    if (count < 3) {
        return std::nullopt;
    }
    return std::sqrt(std::max(0.0, sum_square / count));
}

std::size_t index(SurfaceRegime regime) {
    return static_cast<std::size_t>(regime);
}

void label_flow(FlowRegimeResult& result) {
    if (result.fractions[index(SurfaceRegime::stagnant)] >= 0.50) {
        result.dominant_regime = SurfaceRegime::stagnant;
        result.label = u8"缓滞静水";
    } else if (result.fractions[index(SurfaceRegime::vortex)] >= 0.10) {
        result.dominant_regime = SurfaceRegime::vortex;
        result.label = u8"局部漩涡";
    } else if (result.fractions[index(SurfaceRegime::recirculation)] >= 0.15) {
        result.dominant_regime = SurfaceRegime::recirculation;
        result.label = u8"岸边回流";
    } else {
        result.dominant_regime = SurfaceRegime::mainstream;
        result.label = (result.turbulence_intensity.value_or(0) >= 0.20 ||
            result.direction_consistency.value_or(1) < 0.80) ? u8"强紊动主流" : u8"平顺主流";
    }
}

double robust_residual(double observation, std::vector<double>& neighbors, double epsilon) {
    const double center = median(neighbors);
    for (auto& value : neighbors) {
        value = std::abs(value - center);
    }
    return std::abs(observation - center) / (median(neighbors) + epsilon);
}

}  // namespace

FlowRegimeResult analyze_flow_regime(const FlowField& field, const std::vector<FlowField>& history,
                                    std::optional<double> depth, std::optional<double> published_speed) {
    if (!field_size_matches(field)) {
        throw std::invalid_argument("Flow field dimensions and velocity count differ");
    }
    FlowRegimeResult result;
    if (depth && *depth > 0 && std::isfinite(*depth)) {
        result.water_depth_m = depth;
        if (published_speed && *published_speed >= 0 && std::isfinite(*published_speed)) {
            const double froude = *published_speed / std::sqrt(9.81 * *depth);
            if (std::isfinite(froude)) {
                result.froude_number = froude;
                result.hydraulic_regime = froude < 0.90 - 1e-12 ? HydraulicRegime::subcritical
                    : froude > 1.10 + 1e-12 ? HydraulicRegime::supercritical : HydraulicRegime::critical;
            }
        }
    }
    if (field.velocities.empty()) {
        return result;
    }
    const bool gradient_supported = field.spacing_m > 0 && std::isfinite(field.spacing_m);
    Point sum{};
    double total_speed = 0;
    std::vector<double> speeds;
    speeds.reserve(field.velocities.size());
    for (int row = 0; row < field.rows; ++row) {
        for (int column = 0; column < field.columns; ++column) {
            if (const auto value = sample(field, row, column)) {
                const double speed = std::hypot(value->x, value->y);
                speeds.push_back(speed);
                total_speed += speed;
                sum.x += value->x;
                sum.y += value->y;
            }
        }
    }
    const auto valid_count = speeds.size();
    const double median_speed = valid_count ? median(speeds) : 0;
    const double speed_scale = std::max(median_speed, 0.10);
    const double slow_limit = std::max(0.08, 0.25 * speed_scale);
    Point reference{};
    if (valid_count != 0) {
        for (int row = 0; row < field.rows; ++row) {
            for (int column = 0; column < field.columns; ++column) {
                const auto value = sample(field, row, column);
                if (value && std::hypot(value->x, value->y) >= median_speed) {
                    reference.x += value->x;
                    reference.y += value->y;
                }
            }
        }
        result.direction_consistency = total_speed > 0 ? std::clamp(std::hypot(sum.x, sum.y) / total_speed, 0.0, 1.0) : 0.0;
    }
    const double reference_norm = std::hypot(reference.x, reference.y);

    std::vector<const FlowField*> matching_history;
    for (const auto& previous : history) {
        if (field_size_matches(previous) && previous.rows == field.rows && previous.columns == field.columns &&
            previous.spacing_m == field.spacing_m) {
            matching_history.push_back(&previous);
        }
    }
    std::vector<double> fluctuations;
    int gradient_count = 0, convergence_count = 0, divergence_count = 0;
    result.cells.reserve(field.velocities.size());
    for (int row = 0; row < field.rows; ++row) {
        for (int column = 0; column < field.columns; ++column) {
            FlowRegimeCell cell;
            cell.row = row;
            cell.column = column;
            const auto velocity = sample(field, row, column);
            if (!velocity) {
                result.cells.push_back(cell);
                continue;
            }
            const double speed = std::hypot(velocity->x, velocity->y);
            const auto dx = gradient_supported ? derivative(sample(field, row, column - 1), *velocity,
                sample(field, row, column + 1), field.spacing_m) : std::nullopt;
            const auto dy = gradient_supported ? derivative(sample(field, row - 1, column), *velocity,
                sample(field, row + 1, column), field.spacing_m) : std::nullopt;
            bool vortex = false;
            if (dx && dy) {
                const double omega = dx->y - dy->x;
                const double divergence = dx->x + dy->y;
                const double normal_strain = dx->x - dy->y;
                const double shear_strain = dy->x + dx->y;
                const double q = (omega * omega - normal_strain * normal_strain - shear_strain * shear_strain) / 4;
                cell.vorticity_s_inv = omega;
                cell.divergence_s_inv = divergence;
                cell.q_rot_s_inv2 = q;
                vortex = q > 0 && std::abs(omega) * field.spacing_m / speed_scale > 0.35;
                const double dimensionless_divergence = divergence * field.spacing_m / speed_scale;
                ++gradient_count;
                convergence_count += dimensionless_divergence < -0.35;
                divergence_count += dimensionless_divergence > 0.35;
            }
            if (speed < slow_limit) {
                cell.regime = SurfaceRegime::stagnant;
            } else if (vortex) {
                cell.regime = SurfaceRegime::vortex;
                cell.rotation = *cell.vorticity_s_inv > 0 ? 1 : -1;
                ++result.vortex_count;
            } else if (reference_norm > 1e-12 &&
                (velocity->x * reference.x + velocity->y * reference.y) / reference_norm < -0.20 * speed) {
                cell.regime = SurfaceRegime::recirculation;
            } else {
                cell.regime = SurfaceRegime::mainstream;
            }
            ++result.fractions[index(*cell.regime)];
            if (matching_history.size() >= 2) {
                if (const auto value = fluctuation(matching_history, row, column, *velocity)) {
                    fluctuations.push_back(*value);
                }
            }
            result.cells.push_back(cell);
        }
    }
    if (valid_count) {
        for (auto& fraction : result.fractions) {
            fraction /= valid_count;
        }
        if (!fluctuations.empty()) {
            result.turbulence_intensity = median(fluctuations) / std::max(total_speed / valid_count, 0.05);
        }
        label_flow(result);
    }
    if (gradient_count) {
        result.convergence_fraction = static_cast<double>(convergence_count) / gradient_count;
        result.divergence_fraction = static_cast<double>(divergence_count) / gradient_count;
    }
    return result;
}

std::vector<bool> normalized_median_outliers(const FlowField& field, double epsilon_m_s) {
    if (!field_size_matches(field) || !(epsilon_m_s > 0) || !std::isfinite(epsilon_m_s)) {
        throw std::invalid_argument("Invalid field size or median-test epsilon");
    }
    std::vector<bool> rejected(field.velocities.size());
    std::vector<double> u, v;
    u.reserve(8);
    v.reserve(8);
    for (int row = 0; row < field.rows; ++row) {
        for (int column = 0; column < field.columns; ++column) {
            const auto center = sample(field, row, column);
            if (!center) {
                continue;
            }
            u.clear();
            v.clear();
            for (int dy = -1; dy <= 1; ++dy) {
                for (int dx = -1; dx <= 1; ++dx) {
                    if (dx || dy) {
                        if (const auto value = sample(field, row + dy, column + dx)) {
                            u.push_back(value->x);
                            v.push_back(value->y);
                        }
                    }
                }
            }
            if (u.size() >= 4) {
                const double ru = robust_residual(center->x, u, epsilon_m_s);
                const double rv = robust_residual(center->y, v, epsilon_m_s);
                rejected[offset(field, row, column)] = std::hypot(ru, rv) > 2.0;
            }
        }
    }
    return rejected;
}

FlowField flow_field_from_result(const PairResult& result) {
    FlowField field;
    field.spacing_m = result.grid_spacing_m.value_or(0);
    for (const auto& cell : result.cells) {
        field.rows = std::max(field.rows, cell.row + 1);
        field.columns = std::max(field.columns, cell.column + 1);
    }
    field.velocities.resize(static_cast<std::size_t>(field.rows) * field.columns);
    for (const auto& cell : result.cells) {
        if (cell.metric_valid) {
            field.velocities[offset(field, cell.row, cell.column)] = cell.velocity_m_s;
        }
    }
    return field;
}

}  // namespace flow
