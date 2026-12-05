#include "flow/engine.hpp"

#include <algorithm>
#include <cmath>
#include <set>

namespace flow {

Summary summarize(const std::vector<CellResult>& cells, double min_coverage) {
    Summary summary;
    std::vector<double> speeds;
    for (const auto& cell : cells) {
        summary.eligible_cells += cell.eligible;
        summary.pixel_valid_cells += cell.pixel_valid;
        summary.metric_valid_cells += cell.metric_valid;
        if (cell.velocity_m_s) {
            speeds.push_back(std::hypot(cell.velocity_m_s->x, cell.velocity_m_s->y));
        }
    }
    if (summary.eligible_cells) {
        summary.pixel_coverage = static_cast<double>(summary.pixel_valid_cells) / summary.eligible_cells;
        summary.metric_coverage = static_cast<double>(summary.metric_valid_cells) / summary.eligible_cells;
    }
    if (speeds.size() >= 4 && summary.metric_coverage >= min_coverage) {
        std::sort(speeds.begin(), speeds.end());
        summary.median_speed_m_s = (speeds[speeds.size() / 2] + speeds[(speeds.size() - 1) / 2]) / 2;
        summary.reason = Reason::OK;
    }
    return summary;
}

void SteadyFlow::append(const PairResult& sample) {
    ++frames_sampled_;
    eligible_+=sample.summary.eligible_cells;
    camera_changed_|=sample.reason==Reason::CAMERA_MOVED||sample.reason==Reason::CAL_CONFIGURATION_CHANGED;
    if (sample.reason!=Reason::OK || !sample.gsd_m_per_px) return;
    ++pose_ok_;
    std::set<std::pair<int,int>> observed;
    int valid=0, below=0;
    for (const auto& cell : sample.cells) {
        if (!cell.metric_valid || !cell.velocity_m_s) continue;
        const auto key=std::make_pair(cell.row,cell.column);
        if (!observed.insert(key).second) continue;
        auto v=*cell.velocity_m_s;
        cells_[key].push_back(v);
        ++valid; below+=std::hypot(v.x,v.y)<.15;
    }
    if (valid) bedlock_sum_+=double(below)/valid;
}

SteadySummary SteadyFlow::finish(double min_coverage) const {
    SteadySummary summary;
    summary.frames_sampled=frames_sampled_;
    summary.min_cell_support=std::max(2,(frames_sampled_+4)/5);
    if (!frames_sampled_) return summary;
    const auto median=[](std::vector<double>& values) {
        std::sort(values.begin(),values.end());
        return (values[(values.size()-1)/2]+values[values.size()/2])/2;
    };
    std::vector<double> speeds;
    Point sum{};
    double total=0;
    for (const auto& [key, observations] : cells_) {
        if (observations.size()<static_cast<std::size_t>(summary.min_cell_support)) continue;
        std::vector<double> values,x,y;
        for (auto v : observations) {
            values.push_back(std::hypot(v.x,v.y));
            x.push_back(v.x); y.push_back(v.y);
        }
        speeds.push_back(median(values));
        const auto vx=median(x),vy=median(y);
        total+=std::hypot(vx,vy); sum.x+=vx; sum.y+=vy;
    }
    summary.supported_cells=static_cast<int>(speeds.size());
    summary.coverage=std::min(1.,double(speeds.size())/std::max(1l,std::lround(double(eligible_)/frames_sampled_)));
    summary.bedlock_ratio=bedlock_sum_/frames_sampled_;
    summary.direction_consistency=total>0?std::min(1.,std::hypot(sum.x,sum.y)/total):0;
    if (speeds.size()<3 || summary.coverage<min_coverage || camera_changed_ || pose_ok_<.7*frames_sampled_) return summary;
    const auto value=median(speeds);
    summary.bedlock_withheld=low_consistency_bedlock(value,summary.bedlock_ratio,summary.direction_consistency);
    if (!summary.bedlock_withheld) summary.speed_m_s=value;
    return summary;
}

}  // namespace flow
