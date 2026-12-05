#include "flow/geometry.hpp"

#include <cmath>
#include <iostream>

int main() {
    using flow::Reason;
    const flow::Calibration rectangle{{
        flow::ControlPoint{{32, 207}, {0, 0}}, {{287, 207}, {2.55, 0}},
        {{287, 48}, {2.55, 1.59}}, {{32, 48}, {0, 1.59}},
    }, true};
    const auto calibration = flow::calibrate(rectangle, 320, 240);
    if (!calibration.image_to_world || calibration.reason != Reason::OK) {
        std::cerr << "Valid rectangle rejected\n";
        return 1;
    }
    const auto point = calibration.image_to_world->project({160, 108});
    const auto distance = calibration.image_to_world->distance({70, 150}, {170, 150});
    if (!point || std::abs(point->x - 1.28) > 1e-10 || std::abs(point->y - 0.99) > 1e-10 ||
        !distance || std::abs(*distance - 1) > 1e-10) {
        std::cerr << "Incorrect independent point or scale\n";
        return 1;
    }
    auto perspective = rectangle;
    perspective.controls[2].image_px.x = 247;
    perspective.controls[3].image_px.x = 72;
    const auto oblique = flow::calibrate(perspective, 320, 240);
    if (!oblique.image_to_world ||
        oblique.image_to_world->distance({100, 60}, {200, 60}).value_or(0) <=
        oblique.image_to_world->distance({100, 180}, {200, 180}).value_or(0)) {
        std::cerr << "Incorrect oblique scale\n";
        return 1;
    }
    // Reordering pixel/world pairs together preserves the physical axes.
    auto reordered = rectangle;
    for (std::size_t i = 0; i < rectangle.controls.size(); ++i) {
        reordered.controls[i] = rectangle.controls[(i + 1) % 4];
    }
    const auto shifted = flow::calibrate(reordered, 320, 240);
    const auto same = shifted.image_to_world ? shifted.image_to_world->project({160, 108}) : std::nullopt;
    if (!same || std::abs(same->x - point->x) > 1e-10 || std::abs(same->y - point->y) > 1e-10) {
        std::cerr << "Control correspondence changed the world axes\n";
        return 1;
    }
    auto thin = rectangle;
    thin.controls[2].image_px = {32.00001, 48};
    if (flow::calibrate(thin, 320, 240).reason != Reason::CAL_DEGENERATE) {
        std::cerr << "Nearly coincident control points accepted\n";
        return 1;
    }
    auto crossed = rectangle;
    std::swap(crossed.controls[1].image_px, crossed.controls[2].image_px);
    if (flow::calibrate(crossed, 320, 240).reason != Reason::CAL_DEGENERATE) {
        std::cerr << "Self-intersecting control polygon accepted\n";
        return 1;
    }
    return 0;
}
