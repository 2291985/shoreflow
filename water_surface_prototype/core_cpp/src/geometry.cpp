#include "flow/geometry.hpp"

#include <algorithm>
#include <cmath>

namespace flow {
namespace {

using Matrix = std::array<double, 9>;
using Quad = std::array<Point, 4>;

constexpr double kRelativeEdge = 0.01;
constexpr double kMinCornerSine = 0.02;
constexpr double kMinNormalizedPivot = 1e-5;
constexpr double kMinDenominator = 1e-3;
constexpr double kMaxScaleRatio = 25;

struct Normalization {
    Point center;
    double scale;
    Quad points;
};

bool finite(Point point) {
    return std::isfinite(point.x) && std::isfinite(point.y);
}

Point minus(Point left, Point right) {
    return {left.x - right.x, left.y - right.y};
}

double norm(Point point) {
    return std::hypot(point.x, point.y);
}

std::optional<Normalization> normalize(const Quad& quad) {
    Point center{};
    for (const auto point : quad) {
        center.x += point.x / 4;
        center.y += point.y / 4;
    }
    Normalization value{center, 0, {}};
    for (const auto point : quad) {
        value.scale = std::max(value.scale, norm(minus(point, center)));
    }
    if (!std::isfinite(value.scale) || value.scale <= 0) {
        return std::nullopt;
    }
    for (std::size_t i = 0; i < quad.size(); ++i) {
        const auto offset = minus(quad[i], center);
        value.points[i] = {offset.x / value.scale, offset.y / value.scale};
    }
    return value;
}

bool well_shaped(const Quad& points) {
    bool positive = false;
    bool negative = false;
    for (std::size_t i = 0; i < points.size(); ++i) {
        const auto a = minus(points[(i + 1) % 4], points[i]);
        const auto b = minus(points[(i + 2) % 4], points[(i + 1) % 4]);
        const double la = norm(a), lb = norm(b);
        if (std::min(la, lb) < kRelativeEdge) {
            return false;
        }
        const auto sine = (a.x * b.y - a.y * b.x) / (la * lb);
        if (std::abs(sine) < kMinCornerSine) {
            return false;
        }
        positive |= sine > 0;
        negative |= sine < 0;
    }
    return !(positive && negative);
}

std::optional<Matrix> solve_normalized(const Quad& image, const Quad& world) {
    std::array<std::array<double, 9>, 8> rows{};
    for (std::size_t i = 0; i < image.size(); ++i) {
        const auto [x, y] = image[i];
        const auto [u, v] = world[i];
        rows[2 * i] = {x, y, 1, 0, 0, 0, -u * x, -u * y, u};
        rows[2 * i + 1] = {0, 0, 0, x, y, 1, -v * x, -v * y, v};
    }
    for (std::size_t col = 0; col < 8; ++col) {
        auto pivot = col;
        for (auto row = col + 1; row < 8; ++row) {
            if (std::abs(rows[row][col]) > std::abs(rows[pivot][col])) {
                pivot = row;
            }
        }
        if (std::abs(rows[pivot][col]) < kMinNormalizedPivot) {
            return std::nullopt;
        }
        std::swap(rows[col], rows[pivot]);
        const auto divisor = rows[col][col];
        for (auto& entry : rows[col]) {
            entry /= divisor;
        }
        for (std::size_t row = 0; row < 8; ++row) {
            if (row == col) {
                continue;
            }
            const auto factor = rows[row][col];
            for (std::size_t j = 0; j < 9; ++j) {
                rows[row][j] -= factor * rows[col][j];
            }
        }
    }
    Matrix result{};
    for (std::size_t i = 0; i < 8; ++i) {
        result[i] = rows[i][8];
    }
    result[8] = 1;
    return result;
}

bool stable_projection(const Matrix& h, const Quad& domain) {
    double min_scale = INFINITY;
    double max_scale = 0;
    for (const auto [x, y] : domain) {
        const auto denominator = h[6] * x + h[7] * y + 1;
        if (denominator < kMinDenominator) {
            return false;
        }
        const auto u = (h[0] * x + h[1] * y + h[2]) / denominator;
        const auto v = (h[3] * x + h[4] * y + h[5]) / denominator;
        const auto d_u_dx = (h[0] - u * h[6]) / denominator;
        const auto d_u_dy = (h[1] - u * h[7]) / denominator;
        const auto d_v_dx = (h[3] - v * h[6]) / denominator;
        const auto d_v_dy = (h[4] - v * h[7]) / denominator;
        const auto major = (std::hypot(d_u_dx + d_v_dy, d_v_dx - d_u_dy) +
                            std::hypot(d_u_dx - d_v_dy, d_v_dx + d_u_dy)) / 2;
        const auto minor = major == 0 ? 0 : std::abs(d_u_dx * d_v_dy - d_u_dy * d_v_dx) / major;
        min_scale = std::min(min_scale, minor);
        max_scale = std::max(max_scale, major);
    }
    return min_scale > 0 && std::isfinite(max_scale) && max_scale / min_scale <= kMaxScaleRatio;
}

Matrix multiply(const Matrix& a, const Matrix& b) {
    Matrix result{};
    for (std::size_t i = 0; i < 3; ++i) {
        for (std::size_t j = 0; j < 3; ++j) {
            for (std::size_t k = 0; k < 3; ++k) {
                result[3 * i + j] += a[3 * i + k] * b[3 * k + j];
            }
        }
    }
    return result;
}

}  // namespace

std::optional<Point> Homography::project(Point pixel) const {
    const auto& h = coefficients;
    const auto denominator = h[6] * pixel.x + h[7] * pixel.y + h[8];
    if (!std::isfinite(denominator) || denominator < kMinDenominator) {
        return std::nullopt;
    }
    Point point{
        (h[0] * pixel.x + h[1] * pixel.y + h[2]) / denominator,
        (h[3] * pixel.x + h[4] * pixel.y + h[5]) / denominator,
    };
    return finite(point) ? std::optional<Point>(point) : std::nullopt;
}

std::optional<double> Homography::distance(Point first_px, Point second_px) const {
    const auto first = project(first_px);
    const auto second = project(second_px);
    if (!first || !second) {
        return std::nullopt;
    }
    const auto distance_m = norm(minus(*first, *second));
    return std::isfinite(distance_m) ? std::optional<double>(distance_m) : std::nullopt;
}

CalibrationResult calibrate(const Calibration& calibration, int width, int height) {
    if (!calibration.water_plane_confirmed) {
        return {Reason::CAL_UNVERIFIED, std::nullopt};
    }
    Quad image{}, world{};
    for (std::size_t i = 0; i < image.size(); ++i) {
        image[i] = calibration.controls[i].image_px;
        world[i] = calibration.controls[i].world_m;
        const auto [x, y] = image[i];
        if (!finite(image[i]) || x < 0 || y < 0 || x >= width || y >= height) {
            return {Reason::CAL_OUTSIDE_DOMAIN, std::nullopt};
        }
        if (!finite(world[i])) {
            return {Reason::CAL_DEGENERATE, std::nullopt};
        }
    }
    const auto a = normalize(image);
    const auto b = normalize(world);
    if (!a || a->scale < 8 || !b || !well_shaped(a->points) || !well_shaped(b->points)) {
        return {Reason::CAL_DEGENERATE, std::nullopt};
    }
    const auto normalized = solve_normalized(a->points, b->points);
    if (!normalized || !stable_projection(*normalized, a->points)) {
        return {Reason::CAL_DEGENERATE, std::nullopt};
    }
    const auto scale = 1 / a->scale;
    const Matrix image_to_normalized{scale, 0, -a->center.x * scale,
                                     0, scale, -a->center.y * scale, 0, 0, 1};
    const Matrix normalized_to_world{b->scale, 0, b->center.x,
                                     0, b->scale, b->center.y, 0, 0, 1};
    const Homography result{multiply(normalized_to_world, multiply(*normalized, image_to_normalized))};
    for (std::size_t i = 0; i < image.size(); ++i) {
        const auto point = result.project(image[i]);
        if (!point || norm(minus(*point, world[i])) > std::max(1.0, b->scale) * 1e-8) {
            return {Reason::CAL_DEGENERATE, std::nullopt};
        }
    }
    return {Reason::OK, result};
}

}  // namespace flow
