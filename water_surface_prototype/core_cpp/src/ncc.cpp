#include "flow/ncc.hpp"

#include <algorithm>
#include <cmath>
#include <limits>
#include <stdexcept>

#ifdef FLOW_OPENCV
#include <opencv2/core.hpp>
#include <opencv2/imgproc.hpp>
#endif

namespace flow {
namespace {

struct Statistics {
    double sum = 0;
    double square = 0;

    void add(double value) {
        sum += value;
        square += value * value;
    }

    double variance_sum(double count) const {
        return square - sum * sum / count;
    }
};

Statistics window_statistics(ImageView image, int x, int y, int half) {
    Statistics stats;
    for (int row = y - half; row < y + half; ++row) {
        for (int col = x - half; col < x + half; ++col) {
            stats.add(pixel(image, col, row));
        }
    }
    return stats;
}

double exact_score(ImageView a, ImageView b, int x, int y, int half, int dx, int dy,
                   const Statistics& reference, double count) {
    Statistics candidate;
    double dot = 0;
    for (int row = y - half; row < y + half; ++row) {
        for (int col = x - half; col < x + half; ++col) {
            const double value = pixel(b, col + dx, row + dy);
            candidate.add(value);
            dot += pixel(a, col, row) * value;
        }
    }
    const auto denominator = std::sqrt(reference.variance_sum(count) * candidate.variance_sum(count));
    return denominator > 0
        ? std::clamp((dot - reference.sum * candidate.sum / count) / denominator, -1.0, 1.0)
        : -1.0;
}

std::vector<double> full_scores(ImageView a, ImageView b, int x, int y, int half, int radius,
                                const Statistics& reference, double count, bool accelerate) {
    const int side = 2 * radius + 1;
    std::vector<double> scores(static_cast<std::size_t>(side) * side, -1.0);
#ifdef FLOW_OPENCV
    if (accelerate && a.pixel_stride == 1 && b.pixel_stride == 1) {
        const cv::Mat first(a.height, a.width, CV_8UC1, const_cast<std::uint8_t*>(a.data), a.row_stride);
        const cv::Mat second(b.height, b.width, CV_8UC1, const_cast<std::uint8_t*>(b.data), b.row_stride);
        const auto needle = first(cv::Rect(x - half, y - half, 2 * half, 2 * half));
        const auto haystack = second(cv::Rect(x - half - radius, y - half - radius,
                                              2 * (half + radius), 2 * (half + radius)));
        cv::Mat response;
        cv::matchTemplate(haystack, needle, response, cv::TM_CCOEFF_NORMED);
        for (int j = 0; j < side; ++j) {
            for (int i = 0; i < side; ++i) {
                const double value = response.at<float>(j, i);
                if (std::isfinite(value) && value != 0 && value < 0.9999) {
                    scores[j * side + i] = value;
                } else {
                    // A float response may place a perfect match just below 1.
                    // Recompute it before deciding whether to fit a subpixel shift.
                    scores[j * side + i] =
                        exact_score(a, b, x, y, half, i - radius, j - radius, reference, count);
                }
            }
        }
        return scores;
    }
#endif
    for (int dy = -radius; dy <= radius; ++dy) {
        for (int dx = -radius; dx <= radius; ++dx) {
            scores[(dy + radius) * side + dx + radius] =
                exact_score(a, b, x, y, half, dx, dy, reference, count);
        }
    }
    return scores;
}

struct Peak {
    int index;
    double score;
    double gap;
};

Peak find_peak(const std::vector<double>& scores, int side) {
    const auto winner = std::max_element(scores.begin(), scores.end());
    const auto index = static_cast<int>(winner - scores.begin());
    const int wx = index % side, wy = index / side;
    double runner_up = -1;
    for (int j = 0; j < side; ++j) {
        for (int i = 0; i < side; ++i) {
            if (std::abs(i - wx) > 1 || std::abs(j - wy) > 1) {
                runner_up = std::max(runner_up, scores[j * side + i]);
            }
        }
    }
    return {index, *winner, *winner - runner_up};
}

double refine(double less, double peak, double more) {
    const double curvature = less - 2 * peak + more;
    return curvature >= -1e-8 ? 0.0 : std::clamp(0.5 * (less - more) / curvature, -0.5, 0.5);
}

std::optional<Point> refine_2d(const std::vector<double>& scores, int i, int side) {
    const double center = scores[i];
    const double left = scores[i - 1], right = scores[i + 1];
    const double top = scores[i - side], bottom = scores[i + side];
    const double xx = left - 2 * center + right;
    const double yy = top - 2 * center + bottom;
    const double xy = (scores[i + side + 1] - scores[i + side - 1]
                       - scores[i - side + 1] + scores[i - side - 1]) * 0.25;
    const double det = xx * yy - xy * xy;
    if (xx >= -1e-8 || yy >= -1e-8 || det <= 1e-8) {
        return std::nullopt;
    }
    const double gx = (right - left) * 0.5, gy = (bottom - top) * 0.5;
    const Point delta{(xy * gy - yy * gx) / det, (xy * gx - xx * gy) / det};
    // Stay within the integer peak's pixel. A poor local fit uses the axial estimator.
    if (std::abs(delta.x) > 0.5 || std::abs(delta.y) > 0.5) {
        return std::nullopt;
    }
    return delta;
}

}  // namespace

bool valid_image(ImageView image) {
    if (!image.data || image.width <= 0 || image.height <= 0 || !image.pixel_stride ||
        !image.row_stride || !image.size_bytes) {
        return false;
    }
    const auto last_y = static_cast<std::size_t>(image.height - 1);
    const auto last_x = static_cast<std::size_t>(image.width - 1);
    if (last_x > (image.row_stride - 1) / image.pixel_stride ||
        last_y > (image.size_bytes - 1) / image.row_stride) {
        return false;
    }
    return last_x <= (image.size_bytes - 1 - last_y * image.row_stride) / image.pixel_stride;
}

bool contains_window(ImageView image, int x, int y, int half, int radius) {
    const auto margin = static_cast<std::int64_t>(half) + radius;
    return x >= margin && y >= margin && x + margin <= image.width && y + margin <= image.height;
}

std::uint8_t pixel(ImageView image, int x, int y) {
    return image.data[static_cast<std::size_t>(y) * image.row_stride +
                      static_cast<std::size_t>(x) * image.pixel_stride];
}

NccResponse ncc_response(ImageView first, ImageView second, int x, int y, int radius, const MatchConfig& config) {
    NccResponse response;
    const int half = config.window_px / 2;
    if (!contains_window(first, x, y, half, 0) || !contains_window(second, x, y, half, radius)) {
        return response;
    }
    const double count = config.window_px * config.window_px;
    const auto stats = window_statistics(first, x, y, half);
    const double stddev = std::sqrt(stats.variance_sum(count) / count);
    response.texture_std = stddev;
    if (stddev >= config.min_texture_std) {
        response.scores = full_scores(first, second, x, y, half, radius, stats, count, true);
    }
    return response;
}

Match match_response(const std::vector<double>& scores, int radius, const MatchConfig& config) {
    Match match;
    const int side = 2 * radius + 1;
    const auto [index, score, gap] = find_peak(scores, side);
    const int wx = index % side, wy = index / side;
    if (score < -1) {
        match.reason = Reason::OUTSIDE_ROI;
        return match;
    }
    match.diagnostics.ncc = score;
    const double runner = score - gap;
    bool runner_exists = runner > -1 + 1e-10;
    if (!runner_exists) {
        for (int j = 0; j < side && !runner_exists; ++j) {
            for (int i = 0; i < side && !runner_exists; ++i) {
                runner_exists = (std::abs(i - wx) > 1 || std::abs(j - wy) > 1) && scores[j * side + i] >= -1;
            }
        }
    }
    if (runner_exists) {
        match.diagnostics.peak_gap = std::clamp(gap, 0.0, 2.0);
    }
    if (score < config.min_ncc) {
        match.reason = Reason::POOR_MATCH;
    } else if (!runner_exists || gap < config.min_peak_gap) {
        match.reason = Reason::AMBIGUOUS_PEAK;
    } else if (wx == 0 || wy == 0 || wx == side - 1 || wy == side - 1) {
        match.reason = Reason::SEARCH_LIMIT;
    } else {
        match.shift = {static_cast<double>(wx - radius), static_cast<double>(wy - radius)};
        if (score < 0.999999) {
            // A masked response entry cannot support a local fit.
            for (int dy = -1; dy <= 1; ++dy) {
                for (int dx = -1; dx <= 1; ++dx) {
                    if (scores[index + dy * side + dx] < -1) {
                        match.reason = Reason::OUTSIDE_ROI;
                        return match;
                    }
                }
            }
            const auto delta = refine_2d(scores, index, side);
            match.shift.x += delta ? delta->x : refine(scores[index - 1], score, scores[index + 1]);
            match.shift.y += delta ? delta->y : refine(scores[index - side], score, scores[index + side]);
        }
    }
    return match;
}

Match match_ncc(ImageView first, ImageView second, int x, int y, int radius, const MatchConfig& config) {
    if (!valid_image(first) || !valid_image(second)) {
        throw std::invalid_argument("Invalid image view");
    }
    if (config.window_px < 2 || config.window_px % 2 || config.window_px > 128 || radius < 2 || radius > 64) {
        throw std::invalid_argument("Unsupported NCC window or search radius");
    }
    const int half = config.window_px / 2;
    Match match;
    if (!contains_window(first, x, y, half, 0) || !contains_window(second, x, y, half, radius)) {
        match.reason = Reason::OUTSIDE_ROI;
        return match;
    }
    const double count = config.window_px * config.window_px;
    const auto stats = window_statistics(first, x, y, half);
    const auto stddev = std::sqrt(stats.variance_sum(count) / count);
    match.diagnostics.texture_std = stddev;
    if (stddev == 0 || stddev < config.min_texture_std) {
        match.reason = Reason::LOW_TEXTURE;
        return match;
    }
    auto scores = full_scores(first, second, x, y, half, radius, stats, count, true);
    const int side = 2 * radius + 1;
    auto peak = find_peak(scores, side);
#ifdef FLOW_OPENCV
    // Recheck the full response near a quality cutoff before committing a mask decision.
    constexpr double kScoreGuard = 1e-5;
    if (std::abs(peak.score - config.min_ncc) <= kScoreGuard ||
        std::abs(peak.gap - config.min_peak_gap) <= kScoreGuard) {
        scores = full_scores(first, second, x, y, half, radius, stats, count, false);
        peak = find_peak(scores, side);
    }
#endif
    const auto [index, score, gap] = peak;
    const int wx = index % side, wy = index / side;
    match.diagnostics.ncc = score;
    match.diagnostics.peak_gap = gap;
    if (score < config.min_ncc) {
        match.reason = Reason::POOR_MATCH;
    } else if (gap < config.min_peak_gap) {
        match.reason = Reason::AMBIGUOUS_PEAK;
    } else if (wx == 0 || wy == 0 || wx == side - 1 || wy == side - 1) {
        match.reason = Reason::SEARCH_LIMIT;
    } else if (score >= 0.999999) {
        // A perfect digital match already has an exact integer displacement.
        match.shift = {static_cast<double>(wx - radius), static_cast<double>(wy - radius)};
    } else {
        match.shift = {
            wx - radius + refine(scores[index - 1], score, scores[index + 1]),
            wy - radius + refine(scores[index - side], score, scores[index + side]),
        };
        if (config.profile == MatchProfile::ncc_robust_v2) {
            if (const auto delta = refine_2d(scores, index, side)) {
                match.shift = {wx - radius + delta->x, wy - radius + delta->y};
            }
        }
    }
    return match;
}

}  // namespace flow
