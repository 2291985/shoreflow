#include "flow/engine.hpp"

#include <cmath>
#include <iostream>
#include <stdexcept>

namespace {
using namespace flow;
constexpr int width=164,height=140;
using Bytes=std::vector<std::uint8_t>;

void require(bool condition,const char* message) {
    if (!condition) throw std::runtime_error(message);
}

double pattern(double x,double y) {
    return 124+22*std::cos(.39*x+.34*y)+24*std::sin(.67*x-.39*y)
        +15*std::cos(.18*x-.62*y)+18*std::cos(.71*x+.71*y);
}

OrthoInput sequence(const std::vector<Bytes>& storage,const Bytes& mask) {
    constexpr double scale=.01;
    const auto image=[](const Bytes& bytes) {return ImageView{bytes.data(),bytes.size(),width,height,width,1};};
    OrthoInput input;
    input.calibration=Calibration{{{{{0,0},{0,0}},{{width-1,0},{(width-1)*scale,0}},
        {{width-1,height-1},{(width-1)*scale,(height-1)*scale}},{{0,height-1},{0,(height-1)*scale}}}},true};
    input.water_mask=image(mask);
    for (std::size_t i=0; i<storage.size(); ++i) {
        input.frames.push_back({{image(storage[i]),static_cast<std::uint32_t>(i),
            static_cast<std::int64_t>(i)*80'000'000,"ptv_synthetic"},SimilarityPose{}});
    }
    return input;
}

void translation_and_rotation() {
    const Bytes mask(width*height,1);
    std::vector<Bytes> data(15,Bytes(width*height));
    MatchConfig config;
    config.profile=MatchProfile::ortho_klt_ptv_v1;
    const auto input=sequence(data,mask);
    PairResult result;
    for (double speed : {.023,.118,.43}) {
        for (int k=0;k<15;++k) for (int y=0;y<height;++y) for (int x=0;x<width;++x) {
            data[k][y*width+x]=static_cast<std::uint8_t>(std::lround(pattern(x-speed*k*8.,y)));
        }
        analyze_ortho_sequence(input,config,result);
        require(result.summary.median_speed_m_s.has_value(),"Supported translation should have metric output");
        std::cout << "target " << speed << ", measured " << *result.summary.median_speed_m_s << '\n';
        require(std::abs(*result.summary.median_speed_m_s-speed)<.10*speed,"PTV translation speed outside 10%");
        require(result.ptv->source_counts[0]==result.summary.metric_valid_cells,"PTV sources must account for valid cells");
        require(result.ptv->frames_tracked==(speed<.15?15:7),"Incorrect causal tracking window");
    }
    constexpr double omega=.10;
    const Point center{width*.5,height*.5};
    for (int k=0;k<15;++k) {
        const double a=std::cos(k*.08*omega), b=std::sin(k*.08*omega);
        for (int y=0;y<height;++y) for (int x=0;x<width;++x) {
            const double dx=x-center.x,dy=y-center.y;
            data[k][y*width+x]=static_cast<std::uint8_t>(std::lround(
                pattern(center.x+a*dx+b*dy,center.y-b*dx+a*dy)));
        }
    }
    analyze_ortho_sequence(input,config,result);
    double error=0;
    for (const auto& cell : result.cells) if (cell.velocity_m_s) {
        const auto p=*cell.position_m,v=*cell.velocity_m_s;
        error+=std::hypot(v.x+omega*(p.y-center.y*.01),v.y-omega*(p.x-center.x*.01));
    }
    require(result.summary.metric_valid_cells>=20&&error/result.summary.metric_valid_cells<.015,"PTV rotation field error");
}

void steady_quality() {
    const auto sample=[](double speed,bool coherent) {
        PairResult result;
        result.gsd_m_per_px=.01;
        result.summary.eligible_cells=4;
        for (int i=0;i<4;++i) {
            CellResult c;
            c.column=i;
            c.metric_valid=true;
            c.velocity_m_s=Point{coherent||i%2?speed:-speed,0};
            result.cells.push_back(c);
        }
        return result;
    };
    SteadyFlow sparse;
    for (int i=0;i<23;++i) {
        auto observation=sample(.11,true);
        if (i>=2) observation.cells.clear();
        sparse.append(observation);
    }
    const auto result=sparse.finish(.4);
    require(result.min_cell_support==5&&result.supported_cells==0&&!result.speed_m_s,"20% steady-cell support gate");
    SteadyFlow locked, slow, measured_zero;
    for (int i=0;i<7;++i) {
        locked.append(sample(.078,false));
        slow.append(sample(.118,true));
        measured_zero.append(sample(.023,true));
    }
    require(locked.finish(.4).bedlock_withheld&&!locked.finish(.4).speed_m_s,"Incoherent bed lock must withhold");
    require(slow.finish(.4).speed_m_s==.118,"Coherent slow flow must pass");
    require(measurement_state(measured_zero.finish(.4).speed_m_s)=="MEASURED_NEAR_ZERO","Coherent microflow stays available");
}
}  // namespace

int main() {
    try {
        translation_and_rotation();
        steady_quality();
        std::cout<<"PTV translation, rotation, short/long windows and steady support passed\n";
    } catch (const std::exception& error) {
        std::cerr<<error.what()<<'\n';
        return 1;
    }
}
