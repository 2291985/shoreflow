#pragma once

#include "flow/types.hpp"

namespace flow {

struct Match {
    Reason reason = Reason::OK;
    Point shift;
    CellDiagnostics diagnostics;
};

struct NccResponse {
    std::optional<double> texture_std;
    std::vector<double> scores;
};

bool valid_image(ImageView image);
bool contains_window(ImageView image, int x, int y, int half, int radius);
std::uint8_t pixel(ImageView image, int x, int y);
Match match_ncc(ImageView first, ImageView second, int x, int y, int radius,
                const MatchConfig& config);

// For validated images and a local template. The surface spans offsets [-radius, radius].
NccResponse ncc_response(ImageView first, ImageView second, int x, int y, int radius, const MatchConfig& config);
Match match_response(const std::vector<double>& scores, int radius, const MatchConfig& config);

}  // namespace flow
