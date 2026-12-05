#include "ptv.hpp"

#include <algorithm>
#include <array>
#include <cmath>
#include <iterator>
#include <numeric>

namespace flow {
namespace {

constexpr int patch_radius = 7;
constexpr int pyramid_levels = 3;
constexpr double seed_distance = 8;
constexpr int feature_limit = 240;

struct Level {
    int w, h;
    std::vector<float> image, dx, dy;

    float at(const std::vector<float>& pixels, int x, int y) const {
        return pixels[std::clamp(y, 0, h - 1) * w + std::clamp(x, 0, w - 1)];
    }

    double sample(const std::vector<float>& pixels, double x, double y) const {
        x = std::clamp(x, 0.0, double(w-1)); y = std::clamp(y, 0.0, double(h-1));
        const int ix = static_cast<int>(x), iy = static_cast<int>(y);
        const int jx = std::min(ix + 1, w - 1), jy = std::min(iy + 1, h - 1);
        const double u = x - ix, v = y - iy;
        const double a = pixels[iy*w + ix], b = pixels[iy*w + jx];
        const double c = pixels[jy*w + ix], d = pixels[jy*w + jx];
        return (1-v)*(a + u*(b-a)) + v*(c + u*(d-c));
    }
};

using Pyramid = std::vector<Level>;

void gradients(Level& level) {
    const auto& image = level.image;
    for (int y = 0; y < level.h; ++y) for (int x = 0; x < level.w; ++x) {
        level.dx[y*level.w+x] = .5f*(level.at(image,x+1,y)-level.at(image,x-1,y));
        level.dy[y*level.w+x] = .5f*(level.at(image,x,y+1)-level.at(image,x,y-1));
    }
}

Level level_of(int w, int h) {
    const auto n = static_cast<std::size_t>(w)*h;
    return {w, h, std::vector<float>(n), std::vector<float>(n), std::vector<float>(n)};
}

Pyramid make_pyramid(const std::vector<std::uint8_t>& image, int width, int height) {
    Pyramid levels;
    auto base = level_of(width, height);
    std::copy(image.begin(), image.end(), base.image.begin());
    gradients(base);
    levels.push_back(std::move(base));
    constexpr int weights[] = {1,4,6,4,1};
    while (levels.size() < pyramid_levels) {
        const auto& prev = levels.back();
        if (std::min(prev.w,prev.h) < 20) break;
        auto down = level_of((prev.w+1)/2, (prev.h+1)/2);
        std::vector<float> horizontal(static_cast<std::size_t>(down.w)*prev.h);
        for (int y = 0; y < prev.h; ++y) for (int x = 0; x < down.w; ++x) {
            float sum = 0;
            for (int k = -2; k <= 2; ++k) sum += weights[k+2]*prev.at(prev.image,2*x+k,y);
            horizontal[y*down.w+x] = sum / 16;
        }
        for (int y = 0; y < down.h; ++y) for (int x = 0; x < down.w; ++x) {
            float sum = 0;
            for (int k = -2; k <= 2; ++k) sum += weights[k+2]*horizontal[std::clamp(2*y+k,0,prev.h-1)*down.w+x];
            down.image[y*down.w+x] = sum / 16;
        }
        gradients(down);
        levels.push_back(std::move(down));
    }
    return levels;
}

bool water(const PtvImage& frame, Point p, int w, int h, int margin) {
    const auto x = static_cast<int>(std::lround(p.x)), y = static_cast<int>(std::lround(p.y));
    if (x < margin || y < margin || x + margin >= w || y + margin >= h) return false;
    const auto& m = *frame.water_integral;
    const int stride = w+1, u = (y-margin)*stride, v = (y+margin+1)*stride;
    return m[v+x+margin+1]-m[u+x+margin+1]-m[v+x-margin]+m[u+x-margin] == (2*margin+1)*(2*margin+1);
}

double distance(Point a, Point b) { return std::hypot(a.x-b.x, a.y-b.y); }

std::vector<Point> corners(const Level& level, const PtvImage& frame, const std::vector<Point>& occupied) {
    constexpr int block = 3, inset = 4;
    const int w = level.w, h = level.h, pitch = w+1;
    std::vector<std::array<double,3>> integral(static_cast<std::size_t>(pitch)*(h+1));
    for (int y = 0; y < h; ++y) for (int x = 0; x < w; ++x) {
        const double a = level.dx[y*w+x], b = level.dy[y*w+x];
        auto& value = integral[(y+1)*pitch+x+1];
        const auto& left = integral[(y+1)*pitch+x];
        const auto& top = integral[y*pitch+x+1];
        const auto& diagonal = integral[y*pitch+x];
        value = {a*a+left[0]+top[0]-diagonal[0], a*b+left[1]+top[1]-diagonal[1], b*b+left[2]+top[2]-diagonal[2]};
    }
    std::vector<double> scores(static_cast<std::size_t>(w)*h);
    double max_score = 0;
    for (int y = inset; y < h-inset; ++y) for (int x = inset; x < w-inset; ++x) {
        if (!water(frame, {double(x),double(y)}, w, h, inset)) continue;
        const auto& a = integral[(y-block)*pitch+x-block];
        const auto& b = integral[(y-block)*pitch+x+block+1];
        const auto& c = integral[(y+block+1)*pitch+x-block];
        const auto& d = integral[(y+block+1)*pitch+x+block+1];
        const double xx=d[0]-c[0]-b[0]+a[0], xy=d[1]-c[1]-b[1]+a[1], yy=d[2]-c[2]-b[2]+a[2];
        auto& score = scores[y*w+x];
        score = (xx+yy-std::hypot(xx-yy,2*xy))/2;
        max_score = std::max(max_score,score);
    }
    std::vector<int> peaks;
    const double threshold = std::max(196.0, max_score*.015);
    for (int y = inset; y < h-inset; ++y) for (int x = inset; x < w-inset; ++x) {
        const int index = y*w+x;
        if (scores[index] < threshold) continue;
        bool local = true;
        for (int dy = -1; dy <= 1; ++dy) for (int dx = -1; dx <= 1; ++dx) {
            const auto other = index+dy*w+dx;
            local &= scores[other] < scores[index] || (scores[other] == scores[index] && other >= index);
        }
        if (local) peaks.push_back(index);
    }
    std::sort(peaks.begin(), peaks.end(), [&](int a, int b) {return scores[a] == scores[b] ? a < b : scores[a] > scores[b];});
    std::vector<Point> selected;
    const auto nearby = [](const auto& points, Point p) {
        return std::any_of(points.begin(),points.end(),[&](Point q) {
            const double dx=q.x-p.x, dy=q.y-p.y;
            return dx*dx+dy*dy < seed_distance*seed_distance;
        });
    };
    for (int index : peaks) {
        const Point p{double(index%w),double(index/w)};
        if (!nearby(occupied,p) && !nearby(selected,p)) selected.push_back(p);
        if (selected.size()+occupied.size() >= feature_limit) break;
    }
    return selected;
}

std::optional<Point> lk(const Pyramid& from, const Pyramid& to, Point point) {
    Point d;
    for (int k = static_cast<int>(from.size())-1; k >= 0; --k) {
        const auto& a = from[k]; const auto& b = to[k];
        const double scale = 1 << k, x = point.x/scale, y = point.y/scale;
        d.x *= 2; d.y *= 2;
        std::array<double,225> reference{}, dx{}, dy{};
        double xx=0, xy=0, yy=0;
        int i=0;
        for (int v=-patch_radius; v<=patch_radius; ++v) for (int u=-patch_radius; u<=patch_radius; ++u,++i) {
            reference[i] = a.sample(a.image,x+u,y+v);
            dx[i] = a.sample(a.dx,x+u,y+v); dy[i] = a.sample(a.dy,x+u,y+v);
            xx += dx[i]*dx[i]; xy += dx[i]*dy[i]; yy += dy[i]*dy[i];
        }
        const double det = xx*yy-xy*xy;
        if (det < 1 || (xx+yy-std::hypot(xx-yy,2*xy))/450 < .08) {
            if (k == 0) return std::nullopt;
            continue;
        }
        for (int iteration=0; iteration<20; ++iteration) {
            const double tx=x+d.x, ty=y+d.y;
            if (tx < -2 || ty < -2 || tx > b.w+1 || ty > b.h+1) {
                if (k == 0) return std::nullopt;
                d = {};
                break;
            }
            double ex=0, ey=0;
            i=0;
            for (int v=-patch_radius; v<=patch_radius; ++v) for (int u=-patch_radius; u<=patch_radius; ++u,++i) {
                const double error = reference[i]-b.sample(b.image,tx+u,ty+v);
                ex += dx[i]*error; ey += dy[i]*error;
            }
            const double sx=(yy*ex-xy*ey)/det, sy=(xx*ey-xy*ex)/det;
            d.x += sx; d.y += sy;
            if (sx*sx+sy*sy <= .03*.03) break;
        }
    }
    return Point{point.x+d.x,point.y+d.y};
}

struct Track {
    std::size_t first;
    std::vector<Point> points;
    double fb = 0;
    bool active = true;
};

struct Motion {
    Point center, velocity;
    double length, straightness, fb;
    int steps;
};

std::vector<Motion> track_channel(const std::vector<PtvImage>& frames, const std::vector<Pyramid>& channel,
                                  int w, int h, double gsd, bool foreground) {
    std::vector<Track> tracks;
    const int min_steps = frames.size() == 3 ? 2 : 3;
    for (std::size_t i=0; i<frames.size(); ++i) {
        if (i > 0) for (auto& track : tracks) {
            if (!track.active) continue;
            const auto p = track.points.back();
            const auto q = lk(channel[i-1],channel[i],p);
            const auto back = q && water(frames[i],*q,w,h,2) ? lk(channel[i],channel[i-1],*q) : std::nullopt;
            const double error = back ? distance(p,*back) : 2;
            if (error <= 1) {
                track.points.push_back(*q);
                track.fb = std::max(track.fb,error);
            } else {
                track.active = false;
            }
        }
        if (i != 0 && (i != frames.size()/2 || frames.size()-i <= static_cast<std::size_t>(min_steps))) continue;
        std::vector<Point> occupied;
        for (const auto& track : tracks) if (track.active) occupied.push_back(track.points.back());
        for (Point p : corners(channel[i][0],frames[i],occupied)) tracks.push_back({i,{p}});
    }
    std::vector<Motion> motions;
    for (const auto& track : tracks) {
        const int n = static_cast<int>(track.points.size());
        if (n <= min_steps) continue;
        const auto start = frames[track.first].time_s;
        if (frames[track.first+n-1].time_s-start < .018) continue;
        double path=0, sum_speed=0, sum_speed2=0, sum_t=0, sum_tt=0;
        Point sum{}, sum_xt{};
        for (int k=0; k<n; ++k) {
            const auto p = track.points[k];
            const double t = frames[track.first+k].time_s-start;
            sum.x += p.x; sum.y += p.y; sum_t += t; sum_tt += t*t;
            sum_xt.x += t*p.x; sum_xt.y += t*p.y;
            if (k) {
                const double d=distance(p,track.points[k-1]), speed=d/(frames[track.first+k].time_s-frames[track.first+k-1].time_s);
                path += d; sum_speed += speed; sum_speed2 += speed*speed;
            }
        }
        const double net = distance(track.points.front(),track.points.back());
        const double straightness = path > 1e-3 ? net/path : 1;
        if ((foreground && net < .5) || (path > 1.2 && straightness < .85)) continue;
        const double mean = sum_speed/(n-1);
        const double cv = mean > 0 ? std::sqrt(std::max(0.0,sum_speed2/(n-1)-mean*mean))/mean : 0;
        if (path > 1.8 && cv > .50) continue;
        const double denom = sum_tt-sum_t*sum_t/n;
        if (denom <= 1e-12) continue;
        motions.push_back({{sum.x/n,sum.y/n}, {(sum_xt.x-sum.x*sum_t/n)*gsd/denom,
                           (sum_xt.y-sum.y*sum_t/n)*gsd/denom},net,straightness,track.fb,n-1});
    }
    return motions;
}

double median(std::vector<double>& values) {
    std::sort(values.begin(),values.end());
    return (values[(values.size()-1)/2]+values[values.size()/2])/2;
}

void filter_motion(std::vector<Motion>& motion, int step) {
    std::vector<Motion> filtered;
    for (const auto& m : motion) {
        std::vector<double> xs,ys;
        for (const auto& neighbor : motion) {
            if (&m != &neighbor && distance(m.center,neighbor.center) <= step*1.5) {
                xs.push_back(neighbor.velocity.x); ys.push_back(neighbor.velocity.y);
            }
        }
        if (xs.size() >= 4) {
            const double x=median(xs), y=median(ys);
            for (auto& v : xs) v=std::abs(v-x);
            for (auto& v : ys) v=std::abs(v-y);
            if (std::hypot((m.velocity.x-x)/(median(xs)+.08),(m.velocity.y-y)/(median(ys)+.08)) > 2.5) continue;
        }
        filtered.push_back(m);
    }
    motion = std::move(filtered);
}

}  // namespace

std::vector<std::vector<std::uint8_t>> temporal_residual(const std::vector<PtvImage>& frames) {
    if (frames.empty()) return {};
    const auto n=frames.size(), size=frames.front().pixels->size();
    std::vector<std::vector<std::uint8_t>> residuals(n,std::vector<std::uint8_t>(size));
    for (std::size_t i=0; i<size; ++i) {
        std::array<int,15> values{};
        for (std::size_t j=0; j<n; ++j) values[j]=(*frames[j].pixels)[i];
        std::sort(values.begin(), values.begin()+n);
        const int twice_median = values[(n-1)/2]+values[n/2];
        for (std::size_t j=0; j<n; ++j) residuals[j][i]=static_cast<std::uint8_t>(
            std::clamp(128+2*int((*frames[j].pixels)[i])-twice_median,0,255));
    }
    return residuals;
}

std::vector<PtvCell> track_ptv(const std::vector<PtvImage>& frames, int w, int h, int step, double gsd) {
    const int cols = std::max(0,(w-step)/step), rows = std::max(0,(h-step)/step);
    std::vector<PtvCell> cells(static_cast<std::size_t>(cols)*rows);
    if (frames.size() < 3 || cells.empty()) return cells;
    const auto n = frames.size();
    const auto residuals=temporal_residual(frames);
    std::vector<Pyramid> raw, foreground;
    for (std::size_t j=0; j<n; ++j) {
        raw.push_back(make_pyramid(*frames[j].pixels,w,h));
        foreground.push_back(make_pyramid(residuals[j],w,h));
    }
    auto a = track_channel(frames,raw,w,h,gsd,false);
    auto b = track_channel(frames,foreground,w,h,gsd,true);
    filter_motion(b,step);
    if (frames.size()>7) {
        // A residual of subpixel translation can move differently from the image texture.
        // Prefer coherent, long raw tracks where both channels see the same slow feature.
        Point raw_direction{};
        int raw_slow=0, raw_moving=0;
        for (const auto& m : a) {
            const double v=std::hypot(m.velocity.x,m.velocity.y);
            if (m.length<.6 || m.steps<5 || m.straightness<.85 || v<.015) continue;
            ++raw_moving;
            if (v>=.15) continue;
            ++raw_slow; raw_direction.x+=m.velocity.x/v; raw_direction.y+=m.velocity.y/v;
        }
        if (raw_slow>=8 && raw_slow>=.60*raw_moving && std::hypot(raw_direction.x,raw_direction.y)>=.70*raw_slow) {
            b.erase(std::remove_if(b.begin(),b.end(),[&](const Motion& m) {
                return std::any_of(a.begin(),a.end(),[&](const Motion& r) {
                    const double v=std::hypot(r.velocity.x,r.velocity.y);
                    return v>=.015 && v<.15 && r.length>=.6 && r.steps>=5 && r.straightness>=.85 &&
                        distance(m.center,r.center)<6;
                });
            }),b.end());
        }
    }
    Point direction{};
    std::vector<double> foreground_speeds;
    int moving = 0;
    for (const auto& m : b) {
        const double speed=std::hypot(m.velocity.x,m.velocity.y);
        if (speed < .06 || m.straightness < .85) continue;
        foreground_speeds.push_back(speed);
        ++moving; direction.x+=m.velocity.x/speed; direction.y+=m.velocity.y/speed;
    }
    const bool suppress_bed = moving >= 6 && std::hypot(direction.x,direction.y) >= .6*moving;
    const auto static_cutoff=suppress_bed ? std::clamp(.45*median(foreground_speeds),.035,.15) : 0.;
    a.erase(std::remove_if(a.begin(),a.end(),[&](const Motion& m) {
        const double speed=std::hypot(m.velocity.x,m.velocity.y);
        if (suppress_bed && speed <= static_cutoff) return true;
        return std::any_of(b.begin(),b.end(),[&](const Motion& f) {
            return distance(m.center,f.center) < 4 && distance(m.velocity,f.velocity) < std::max(.04,.3*speed);
        });
    }),a.end());
    if (suppress_bed) {
        a.insert(a.end(),b.begin(),b.end());
        filter_motion(a,step);
    } else {
        filter_motion(a,step);
        a.insert(a.end(),b.begin(),b.end());
    }
    std::vector<std::vector<Motion>> buckets(cells.size());
    for (const auto& m : a) {
        const int col=static_cast<int>(std::floor(m.center.x/step+.5))-1;
        const int row=static_cast<int>(std::floor(m.center.y/step+.5))-1;
        if (col >= 0 && col < cols && row >= 0 && row < rows) buckets[row*cols+col].push_back(m);
    }
    for (std::size_t i=0; i<buckets.size(); ++i) {
        auto& cell = cells[i];
        auto& bucket = buckets[i];
        if (bucket.empty()) continue;
        std::stable_sort(bucket.begin(),bucket.end(),[](const Motion& a, const Motion& b) {return a.steps>b.steps;});
        std::vector<Point> accepted;
        std::vector<double> x,y;
        Point direction_sum{};
        for (const auto& m : bucket) {
            if (std::any_of(accepted.begin(),accepted.end(),[&](Point p) {return distance(p,m.center)<4;})) continue;
            accepted.push_back(m.center);
            x.push_back(m.velocity.x); y.push_back(m.velocity.y);
            cell.steps=std::max(cell.steps,m.steps);
            cell.fb_error=std::max(cell.fb_error,m.fb);
            const double speed=std::hypot(m.velocity.x,m.velocity.y);
            if (m.length >= .6 && speed >= .015 && m.straightness >= .85) {
                ++cell.moving_tracks; cell.straightness+=m.straightness;
                direction_sum.x+=m.velocity.x/speed; direction_sum.y+=m.velocity.y/speed;
            }
        }
        cell.tracks=static_cast<int>(x.size());
        cell.velocity={median(x),median(y)};
        if (cell.moving_tracks) {
            cell.straightness/=cell.moving_tracks;
            cell.coherence=std::hypot(direction_sum.x,direction_sum.y)/cell.moving_tracks;
        }
    }
    return cells;
}

}  // namespace flow
