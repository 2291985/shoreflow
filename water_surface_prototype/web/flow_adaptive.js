'use strict';
// High-resolution, sparse PIV-style correlation. All reported coordinates and
// displacements are in the low-resolution analysis grid, even when measured
// from a higher-resolution frame.
function waterMatch(a,b,x,y,w,h,tx,ty,half,range,stride,robust=false){
  const cx=Math.round(tx),cy=Math.round(ty),margin=half+range;
  if(x<half||y<half||x>=w-half||y>=h-half||cx<margin||cy<margin||cx>=w-margin||cy>=h-margin)return {reason:'boundary'};
  const values=[],offsets=[];let sum=0,square=0;
  for(let j=-half;j<=half;j+=stride)for(let i=-half;i<=half;i+=stride){
    const v=a[(y+j)*w+x+i];values.push(v);offsets.push(j*w+i);sum+=v;square+=v*v;
  }
  const n=values.length,variance=square-sum*sum/n;
  if(variance/n<36)return {reason:'weak_texture'};
  const side=2*range+1,scores=new Float32Array(side*side);let best=-2,bx=0,by=0;
  for(let dy=-range;dy<=range;dy++)for(let dx=-range;dx<=range;dx++){
    const base=(cy+dy)*w+cx+dx;let s=0,q=0,c=0;
    for(let k=0;k<n;k++){const v=b[base+offsets[k]];s+=v;q+=v*v;c+=values[k]*v;}
    const den=Math.sqrt(variance*(q-s*s/n)),score=den>0?(c-sum*s/n)/den:-2;
    scores[(dy+range)*side+dx+range]=score;
    if(score>best){best=score;bx=dx;by=dy;}
  }
  if(best<.72)return {reason:'low_correlation'};
  if(Math.abs(bx)===range||Math.abs(by)===range)return {reason:'search_limit'};
  let second=-2;
  for(let dy=-range;dy<=range;dy++)for(let dx=-range;dx<=range;dx++)if(Math.abs(dx-bx)>1||Math.abs(dy-by)>1)second=Math.max(second,scores[(dy+range)*side+dx+range]);
  if(best-second<.04)return {reason:'ambiguous_peak'};
  const at=(dx,dy)=>scores[(dy+range)*side+dx+range];
  function sub(m,p){const c=m-2*best+p;return best>=.9995||c>=-.01?0:Math.max(-.5,Math.min(.5,.5*(m-p)/c));}
  const coupled=robust&&best<.9995?refineCorrelationPeak2d(at,bx,by,best):null;
  return {dx:cx+bx-x,dy:cy+by-y,sx:coupled?.sx??sub(at(bx-1,by),at(bx+1,by)),
    sy:coupled?.sy??sub(at(bx,by-1),at(bx,by+1)),score:best,peak_margin:best-second};
}
function waterTrack(a,b,x,y,w,h,tx,ty,half,range,stride,scale,robust=false){
  const f=waterMatch(a,b,x,y,w,h,tx,ty,half,range,stride,robust);
  if(f.reason)return f;
  const back=waterMatch(b,a,x+f.dx,y+f.dy,w,h,x,y,half,range,stride,robust);
  if(back.reason||Math.hypot(f.dx+back.dx,f.dy+back.dy)>1.5*scale)return {reason:'forward_backward'};
  return f;
}
function validWindow(x,y,region,w,h,margin){
  return region.mask?maskPatch(x,y,region.mask,w,h,margin):waterPatch(x,y,region.polygon,margin);
}
function flowDirection(x,y){return (Math.atan2(y,x)*180/Math.PI+360)%360;}
function consistentFlowPair(a,b){
  const ax=a.dx/a.dt,ay=a.dy/a.dt,bx=b.dx/b.dt,by=b.dy/b.dt;
  const tolerance=Math.max(.28/a.dt+.28/b.dt,.55*Math.max(Math.hypot(ax,ay),Math.hypot(bx,by)));
  return Math.hypot(ax-bx,ay-by)<=tolerance;
}
function adaptiveFlow(current,priors,w,h,hw,hh,reference,calibration,poseStable,poseGateReason=null,profile=null){
  if(isOrthoProfile(profile)){
    const result=orthoFlow(current,priors,w,h,hw,hh,calibration,poseStable,poseGateReason,profile);
    return Object.assign(result,countMetricCells(result.vectors.map(v=>v.speed),result.eligible));
  }
  const robust=profile===ROBUST_FLOW_PROFILE;
  const scaleX=hw/w,scaleY=hh/h,scale=Math.min(scaleX,scaleY),vectors=[],rejected=[];
  const pairs=priors.map(frame=>{const motion=composeMotion(current.transform,inverseMotion(frame.transform));return {frame,motion,inv:inverseMotion(motion),dt:current.t-frame.t};})
    .filter(p=>p.dt>=.018&&p.dt<=.3).sort((a,b)=>Math.abs(a.dt-.067)-Math.abs(b.dt-.067)).slice(0,3);
  let eligible=0;
  const gcpMode=!!calibration&&(calibration.mode==='gcp4'||!!calibration.homography);
  const metric=!!calibration&&poseStable&&(gcpMode||!!reference);
  function measure(x,y,pair){
    const p=transformPoint(pair.inv,x,y),x0=Math.round(p.x),y0=Math.round(p.y);
    if(!regionPatch(x0,y0,pair.frame.region,w,h))return {reason:'boundary'};
    const pred=transformPoint(pair.motion,x0,y0);
    // Pixel centers remain aligned in the low-resolution grid after scaling.
    const sx=Math.round((x0+.5)*scaleX-.5),sy=Math.round((y0+.5)*scaleY-.5);
    const tx=sx+(pred.x-x0)*scaleX,ty=sy+(pred.y-y0)*scaleY;
    const baseRange=Math.max(4,Math.round(5*scale)),stride=Math.max(2,Math.round(1.5*scale));
    const fits=(half,range)=>{
      const margin=Math.ceil((half+range)/scale);
      return validWindow(x0,y0,pair.frame.region,w,h,margin)&&validWindow(x,y,current.region,w,h,margin);
    };
    let matched,half;
    for(const base of [7,11]){
      const size=Math.max(5,Math.round(base*scale));
      if(!fits(size,baseRange))continue;
      half=size;
      matched=waterTrack(pair.frame.high,current.high,sx,sy,hw,hh,tx,ty,half,baseRange,stride,scale,robust);
      if(!matched.reason)break;
    }
    if(robust&&matched?.reason){
      const weak=matched.reason==='weak_texture'||matched.reason==='low_correlation';
      const clipped=matched.reason==='search_limit';
      const largerHalf=weak?Math.max(half,Math.round(15*scale)):half;
      const largerRange=clipped?Math.ceil(1.5*baseRange):baseRange;
      if((weak||clipped)&&fits(largerHalf,largerRange)){
        const retry=waterTrack(pair.frame.high,current.high,sx,sy,hw,hh,tx,ty,largerHalf,largerRange,stride,scale,true);
        if(!retry.reason){matched=retry;half=largerHalf;}
      }
    }
    if(!matched||matched.reason){
      // Coarse-grid search also covers faster displacements outside the high-res
      // local search. Keep the original correlation and consistency thresholds.
      const low=track(pair.frame.gray,current.gray,x0,y0,w,h,pred.x,pred.y,robust);
      if(!low)return {reason:matched?.reason||'boundary'};
      const endX=x0+low.dx+low.subX,endY=y0+low.dy+low.subY;
      if(!regionPatch(Math.round(endX),Math.round(endY),current.region,w,h))return {reason:'boundary'};
      return {x0,y0,endX,endY,dx:endX-pred.x,dy:endY-pred.y,score:low.score,dt:pair.dt,from_t:pair.frame.t,fromTransform:pair.frame.transform,window_px:15,method:'coarse_grid'};
    }
    const endX=x0+(matched.dx+matched.sx)/scaleX,endY=y0+(matched.dy+matched.sy)/scaleY;
    if(!regionPatch(Math.round(endX),Math.round(endY),current.region,w,h))return {reason:'boundary'};
    return {x0,y0,endX,endY,dx:endX-pred.x,dy:endY-pred.y,score:matched.score,dt:pair.dt,from_t:pair.frame.t,fromTransform:pair.frame.transform,window_px:2*half+1,method:'high_resolution'};
  }
  for(let y=16;y<h-15;y+=step)for(let x=16;x<w-15;x+=step){
    if(!regionPatch(x,y,current.region,w,h)||!pairs.some(p=>{const q=transformPoint(p.inv,x,y);return regionPatch(Math.round(q.x),Math.round(q.y),p.frame.region,w,h);}))continue;
    if(reference&&Math.hypot(x-reference.x,y-reference.y)<35)continue;
    eligible++;const matches=[];let reason='boundary';
    for(const pair of pairs){
      const m=measure(x,y,pair);
      if(m.reason){reason=m.reason;continue;}
      matches.push(m);
      if(matches.length===3||(matches.length===2&&(!robust||consistentFlowPair(matches[0],matches[1]))))break;
    }
    if(!matches.length){rejected.push({x,y,reason});continue;}
    let support=1,chosen=matches[0];
    if(matches.length>=2){
      let [a,b,c]=matches;
      if(!consistentFlowPair(a,b)){
        if(c&&consistentFlowPair(a,c))b=c;
        else if(c&&consistentFlowPair(b,c)){a=b;b=c;}
        else{rejected.push({x,y,reason:'temporal_disagreement'});continue;}
      }
      support=2;chosen=a.dt>=b.dt&&a.score>=b.score-.08?a:b;
    }else if(chosen.score<.80){rejected.push({x,y,reason:'single_pair_low_confidence'});continue;}
    const {x0,y0,endX,endY,dx,dy,score,dt,from_t,fromTransform,window_px,method}=chosen;
    const v={x,y,dx,dy,raw_dx:endX-x0,raw_dy:endY-y0,from_x:x0,from_y:y0,score,pixel_speed:Math.hypot(dx,dy)/dt,
      image_direction_deg:Math.hypot(dx,dy)>.15?flowDirection(dx,-dy):null,dt_s:dt,from_t_s:from_t,window_px,method,temporal_support:support};
    if(metric){
      const proj=projectMetricDisplacement(x0,y0,endX,endY,dt,w,h,calibration,fromTransform,current.transform);
      if(proj.valid){
        v.x_m=proj.x_m;v.y_m=proj.y_m;v.vx=proj.vx;v.vy=proj.vy;v.speed=proj.speed;
        v.metric_direction_deg=Math.hypot(dx,dy)>.15?flowDirection(v.vx,v.vy):null;
        v.metric_valid=true;
      }else{
        v.metric_valid=false;
        v.projection_reason=proj.reason;
      }
    }
    vectors.push(v);
  }
  return {vectors,eligible,rejected,...countMetricCells(vectors.map(v=>v.speed),eligible),stable:poseStable,calibrated:metric,calibration_mode:gcpMode?'gcp4':(calibration?'pinhole':null),pose_mode:gcpMode?(calibration.poseMode||'compensated'):(calibration?'fixed':null),pose_gate_reason:poseGateReason,dt:pairs[0]?.dt||0,sampling_mode:'adaptive_multi_pair',candidate_intervals_s:pairs.map(p=>p.dt),measurement_width:hw,measurement_height:hh,...(robust?{measurement_profile:profile}:{})};
}
const ORTHO_FLOW_PROFILE = 'ortho_ensemble_nmt_v1';
const NEAR_ZERO_THRESHOLD_M_S = 0.03;
function countMetricCells(speeds, eligible) {
  const valid = speeds.filter(Number.isFinite);
  const nearZero = valid.filter(speed => speed <= NEAR_ZERO_THRESHOLD_M_S).length;
  return {
    near_zero_threshold_m_s: NEAR_ZERO_THRESHOLD_M_S,
    valid_near_zero_cells: nearZero,
    valid_nonzero_cells: valid.length - nearZero,
    withheld_or_rejected_cells: Math.max(0, eligible - valid.length),
  };
}
const ORTHO_MIN_DT = 0.018, ORTHO_MAX_DT = 0.3;
const ORTHO_MAX_SIDE = 512;
const orthoFrameCache = new WeakMap();

function orthoMedianInterval(intervals) {
  return intervals.sort((a,b) => a-b)[(intervals.length - 1) >> 1] ?? 0;
}
function orthoFrameWindow(current, priors, limit=7) {
  const recent = [...priors, current].slice(-limit);
  const intervals = recent.slice(1).map((frame, i) => frame && recent[i] ? frame.t - recent[i].t : NaN);
  // The source cadence can be shorter than the minimum measurement interval.
  // At high frame rates, keep the continuous source frames and select a longer pair lag.
  const cadence = orthoMedianInterval(intervals.filter(dt => dt > 0 && dt <= ORTHO_MAX_DT));
  let start = 0, reason = null;
  for (let i = 0; i < intervals.length; i++) {
    const dt = intervals[i];
    if (!Number.isFinite(dt) || dt > ORTHO_MAX_DT || dt > cadence * 2.5) reason = 'TIME_GAP';
    else if (dt <= 0) reason = 'TIME_NON_MONOTONIC';
    else if (dt < cadence * .4) reason = 'TIME_TOO_SHORT';
    else continue;
    start = i + 1;
  }
  const cutAt=start?recent[start]?.t:null;
  while (limit>7 && start+1<recent.length && current.t-recent[start].t>1.2) start++;
  return {frames: recent.slice(start), cadence, reason, cutAt};
}
function orthoQuadArea(points) {
  const [ox, oy] = points[0];
  return Math.abs(points.reduce((area, [x, y], i) => {
    const [x1, y1] = points[(i + 1) % points.length];
    return area + (x - ox) * (y1 - oy) - (y - oy) * (x1 - ox);
  }, 0)) / 2;
}
function orthoGeometry(calibration, profile=ORTHO_FLOW_PROFILE, sourceScale=1) {
  if (!calibration?.water_plane_confirmed || calibration.controls?.length !== 4 || !calibration.homography) return null;
  const controls = calibration.controls;
  const world = controls.map(p => p.world_m), image = controls.map(p => p.image_px);
  const minX = Math.min(...world.map(p => p[0])), minY = Math.min(...world.map(p => p[1]));
  const spanX = Math.max(...world.map(p => p[0])) - minX, spanY = Math.max(...world.map(p => p[1])) - minY;
  const gsd = Math.max(Math.sqrt(orthoQuadArea(world) / orthoQuadArea(image)) / sourceScale, Math.max(spanX, spanY) / (ORTHO_MAX_SIDE - 1));
  if (!(gsd > 0 && Number.isFinite(gsd))) return null;
  const width = Math.min(ORTHO_MAX_SIDE, Math.floor(spanX / gsd + 1e-7) + 1);
  const height = Math.min(ORTHO_MAX_SIDE, Math.floor(spanY / gsd + 1e-7) + 1);
  const [a, b, c, d, e, f, g, h, i] = calibration.homography;
  // Adjugate is sufficient because homogeneous coordinates cancel the determinant.
  const inverse = [e*i-f*h, c*h-b*i, b*f-c*e, f*g-d*i, a*i-c*g, c*d-a*f, d*h-e*g, b*g-a*h, a*e-b*d];
  const configuredStep = Number.isInteger(calibration.grid_step_px) && calibration.grid_step_px > 0 ? calibration.grid_step_px : step;
  const pixelStep=isPtvProfile(profile)?Math.min(14,configuredStep):configuredStep;
  const cols = Math.floor((width - pixelStep) / pixelStep), rows = Math.floor((height - pixelStep) / pixelStep);
  const gridKey = [width, height, minX, minY, gsd, ...inverse, ...image.flat(), ...Object.values(calibration.anchorTransform || identityMotion)].join(',');
  return {width, height, minX, minY, gsd, pixelStep, cols, rows, inverse, image, gridKey};
}
function orthoProject(grid, x, y) {
  const h = grid.inverse, den = h[6] * x + h[7] * y + h[8];
  return {x: (h[0] * x + h[1] * y + h[2]) / den, y: (h[3] * x + h[4] * y + h[5]) / den};
}
function orthoPixelCenters(grid, calibration) {
  const xs = new Float64Array(grid.width * grid.height).fill(NaN), ys = new Float64Array(xs.length);
  for (let j = 0; j < grid.height; j++) for (let i = 0; i < grid.width; i++) {
    const p = orthoProject(grid, grid.minX + i * grid.gsd, grid.minY + j * grid.gsd), index = j * grid.width + i;
    if (insideControls(p.x, p.y, calibration.controls)) {
      xs[index] = p.x; ys[index] = p.y;
    }
  }
  return {xs, ys};
}
function orthoResample(frame, grid, calibration, w, h, hw, hh, getCenters) {
  const high = frame.high?.length === hw * hh;
  const source = high ? frame.high : frame.gray, sw = high ? hw : w, sh = high ? hh : h;
  const cacheKey = grid.gridKey + '|' + [w, h, sw, sh].join(',');
  const cached = orthoFrameCache.get(frame);
  if (cached?.key === cacheKey) return cached.image;
  const {width, height} = grid, {xs, ys} = getCenters(), mask = regionMask(frame.region, w, h);
  const values = new Float32Array(width * height), valid = new Uint8Array(values.length);
  const t = composeMotion(frame.transform || identityMotion, inverseMotion(calibration.anchorTransform || identityMotion));
  for (let n = 0; n < xs.length; n++) {
    if (!Number.isFinite(xs[n])) continue;
    const x = t.a * xs[n] - t.b * ys[n] + t.tx, y = t.b * xs[n] + t.a * ys[n] + t.ty;
    const mx = Math.round(x), my = Math.round(y);
    if (mx < 0 || mx >= w || my < 0 || my >= h || !mask[my * w + mx]) continue;
    const rx = (x + 0.5) * sw / w - 0.5, ry = (y + 0.5) * sh / h - 0.5;
    if (rx < -1e-8 || ry < -1e-8 || rx > sw - 1 + 1e-8 || ry > sh - 1 + 1e-8) continue;
    const sx = Math.max(0, Math.min(sw - 1, rx)), sy = Math.max(0, Math.min(sh - 1, ry));
    const ix = Math.floor(sx), iy = Math.floor(sy), u = sx - ix, v = sy - iy;
    const ix1 = Math.min(ix + 1, sw - 1), iy1 = Math.min(iy + 1, sh - 1);
    const a = source[iy * sw + ix], b = source[iy * sw + ix1], c = source[iy1 * sw + ix], d = source[iy1 * sw + ix1];
    values[n] = (1-v) * (a + (b-a)*u) + v * (c + (d-c)*u);
    valid[n] = 1;
  }
  const pitch = width + 1, integral = new Int32Array(pitch * (height + 1));
  for (let j = 0; j < height; j++) {
    let row = 0;
    for (let i = 0; i < width; i++) {
      row += valid[j * width + i];
      integral[(j + 1) * pitch + i + 1] = integral[j * pitch + i + 1] + row;
    }
  }
  const image = {values, valid, integral};
  orthoFrameCache.set(frame, {key: cacheKey, image});
  return image;
}
function orthoPatchFits(image, x, y, half, {width, height}) {
  const x0 = x - half, x1 = x + half + 1, y0 = y - half, y1 = y + half + 1;
  if (x0 < 0 || y0 < 0 || x1 > width || y1 > height) return false;
  const p = width + 1, sum = image.integral;
  return sum[y1 * p + x1] - sum[y1 * p + x0] - sum[y0 * p + x1] + sum[y0 * p + x0] === (2 * half + 1) ** 2;
}
function orthoPairSurface(a, b, x, y, grid, half, range) {
  if (!orthoPatchFits(a, x, y, half, grid)) return {reason: 'boundary'};
  const {width, height} = grid, source = a.values, target = b.values, integral = b.integral, pitch = width + 1;
  const n = (half + 1) ** 2, patchArea = (2 * half + 1) ** 2;
  const centered = new Float64Array(n), offsets = new Int32Array(n);
  let sum = 0, square = 0;
  let k = 0;
  for (let j = -half; j <= half; j += 2) for (let i = -half; i <= half; i += 2) {
    const offset = j * width + i, v = source[y * width + x + offset];
    centered[k] = v; offsets[k++] = offset; sum += v; square += v*v;
  }
  const variance = square - sum*sum/n, mean = sum/n;
  if (variance / n < (grid.ptv ? 25 : 36)) return {reason: 'weak_texture'};
  for (let k = 0; k < n; k++) centered[k] -= mean;
  const side = 2 * range + 1, scores = new Float32Array(side * side).fill(NaN);
  const minX = Math.max(-range, half - x), maxX = Math.min(range, width - half - x - 1);
  const minY = Math.max(-range, half - y), maxY = Math.min(range, height - half - y - 1);
  for (let dy = minY; dy <= maxY; dy++) for (let dx = minX; dx <= maxX; dx++) {
    const x0 = x + dx - half, x1 = x + dx + half + 1;
    const y0 = (y + dy - half) * pitch, y1 = (y + dy + half + 1) * pitch;
    if (integral[y1+x1]-integral[y1+x0]-integral[y0+x1]+integral[y0+x0] !== patchArea) continue;
    const pivot = (y+dy)*width + x+dx;
    let s = 0, q = 0, cross = 0;
    for (let k = 0; k < n; k++) {
      const v = target[pivot + offsets[k]];
      s += v; q += v*v; cross += centered[k]*v;
    }
    const den = variance * (q - s*s/n);
    if (den > 0) scores[(dy + range)*side + dx + range] = cross / Math.sqrt(den);
  }
  return {range, side, scores};
}
function orthoSampleScore(surface, x, y) {
  if (x < -surface.range - 1e-8 || y < -surface.range - 1e-8 || x > surface.range + 1e-8 || y > surface.range + 1e-8) return NaN;
  const x0 = Math.floor(x + 1e-9), y0 = Math.floor(y + 1e-9), u = x-x0, v = y-y0;
  const {range, side, scores} = surface, index = (y0 + range)*side + x0 + range;
  const a = scores[index];
  // Avoid loading off-grid or masked neighbors when a discrete score has full weight.
  if (u < 1e-8 && v < 1e-8) return a;
  if ((u >= 1e-8 && x0 >= range) || (v >= 1e-8 && y0 >= range)) return NaN;
  if (u < 1e-8) return a + v*(scores[index + side]-a);
  if (v < 1e-8) return a + u*(scores[index + 1]-a);
  const b = scores[index+1], c = scores[index+side], d = scores[index+side+1];
  return (1-v)*(a + (b-a)*u) + v*(c + (d-c)*u);
}
function orthoEnsemblePeak(pairs, images, x, y, grid, half, range, dt, forward = null) {
  const surfaces = [];
  let reason = 'boundary';
  for (const pair of pairs) {
    const ratio = pair.dt / dt;
    const cx = forward ? x + Math.round(forward.dx * ratio) : x;
    const cy = forward ? y + Math.round(forward.dy * ratio) : y;
    const surface = orthoPairSurface(images[forward ? pair.end : pair.start], images[forward ? pair.start : pair.end], cx, cy, grid, half, Math.ceil(range * ratio - 1e-9));
    if (!surface.reason) surfaces.push({surface, ratio});
    else if (surface.reason === 'weak_texture') reason = surface.reason;
  }
  if (surfaces.length < 2) return {reason};
  const side = 2 * range + 1, scores = new Float32Array(side * side).fill(NaN);
  const requireSupport = Math.max(2, Math.ceil(surfaces.length * .75));
  const at = (dx, dy) => scores[(dy + range) * side + dx + range];
  let best = -Infinity, bx = 0, by = 0, support = 0;
  for (let dy = -range; dy <= range; dy++) for (let dx = -range; dx <= range; dx++) {
    let sum = 0, count = 0;
    for (const {surface, ratio} of surfaces) {
      const score = orthoSampleScore(surface, dx * ratio, dy * ratio);
      if (Number.isFinite(score)) {sum += score; count++;}
    }
    if (count < requireSupport) continue;
    const score = sum / count;
    scores[(dy+range)*side+dx+range] = score;
    if (score > best) {best = score; bx = dx; by = dy; support = count;}
  }
  if (!Number.isFinite(best)) return {reason: 'boundary'};
  if (best < .62) return {reason: 'low_correlation'};
  if (Math.abs(bx) === range || Math.abs(by) === range) return {reason: 'search_limit'};
  let second = -Infinity;
  for (let dy = -range; dy <= range; dy++) for (let dx = -range; dx <= range; dx++) {
    const score = at(dx,dy);
    if (Number.isFinite(score) && (Math.abs(dx-bx)>1 || Math.abs(dy-by)>1)) second = Math.max(second, score);
  }
  if (best-second < .04) return {reason: 'ambiguous_peak'};
  const offset = best < .9995 ? refineCorrelationPeak2d(at, bx, by, best) : null;
  return {dx: bx + (offset?.sx || 0), dy: by + (offset?.sy || 0), score: best, peak_margin: Number.isFinite(second) ? best-second : null, support};
}
function orthoNormalizedMedianOutliers(vectors, epsilon, tau = 2) {
  const key = (row, column) => row + ',' + column;
  const mesh = new Map(vectors.map(v => [key(v.row, v.column), v])), rejected = [];
  function median(values) {
    values.sort((a, b) => a-b);
    return (values[values.length >> 1] + values[(values.length - 1) >> 1]) / 2;
  }
  for (const v of vectors) {
    const u = [], w = [];
    for (let dy = -1; dy <= 1; dy++) for (let dx = -1; dx <= 1; dx++) {
      if (dx === 0 && dy === 0) continue;
      const neighbor = mesh.get(key(v.row+dy, v.column+dx));
      if (neighbor) {u.push(neighbor.vx); w.push(neighbor.vy);}
    }
    if (u.length < 4) continue;
    const mu = median(u), mv = median(w);
    const ru = (v.vx - mu) / (median(u.map(a => Math.abs(a-mu))) + epsilon);
    const rv = (v.vy - mv) / (median(w.map(a => Math.abs(a-mv))) + epsilon);
    if (Math.hypot(ru, rv) > tau) rejected.push(v);
  }
  return rejected;
}
function orthoFlow(current, priors, w, h, hw, hh, calibration, poseStable, poseGateReason, profile=ORTHO_FLOW_PROFILE) {
  const ptv=isPtvProfile(profile), pure=profile===PTV_FLOW_PROFILE;
  const vectors = [], rejected = [];
  const gcpMode = calibration?.mode === 'gcp4' || !!calibration?.homography;
  const result = {
    vectors, rejected, eligible: 0, stable: poseStable, calibrated: false,
    calibration_mode: gcpMode ? 'gcp4' : calibration ? 'pinhole' : null,
    pose_mode: gcpMode ? calibration.poseMode || 'compensated' : null, pose_gate_reason: poseGateReason,
    dt: 0, sampling_mode: 'ortho_ensemble', candidate_intervals_s: [], measurement_width: hw, measurement_height: hh,
    measurement_profile: profile, ortho_grid: null, ortho_gate_reason: null,
    ...(ptv?{source_breakdown:{ptv_only:0,piv_only:0,fused:0,bedlock_rescued:0}}:{}),
  };
  const grid = orthoGeometry(calibration,profile,ptv?Math.sqrt(hw/w*hh/h):1);
  if (!grid || !poseStable) {
    result.ortho_gate_reason = !grid ? 'CAL_UNVERIFIED' : poseGateReason || 'STATIC_REFERENCE_UNRELIABLE';
    return result;
  }
  grid.ptv=ptv;
  result.calibrated = true;
  result.ortho_grid = {
    min_x_m: grid.minX, min_y_m: grid.minY, gsd_m_per_px: grid.gsd, spacing_m: grid.pixelStep * grid.gsd,
    grid_step_px: grid.pixelStep, width: grid.width, height: grid.height, rows: Math.max(0, grid.rows), columns: Math.max(0, grid.cols),
  };
  result.measurement_width = grid.width;
  result.measurement_height = grid.height;
  const {frames:trackFrames, reason} = orthoFrameWindow(current, priors, orthoHistoryLimit(profile));
  const frames=trackFrames.slice(-7);
  if (frames.length < 3) {
    result.ortho_gate_reason = reason || 'ENSEMBLE_WARMUP';
    return result;
  }
  const toPairs = (lag, maxInterval) => {
    const pairs = [];
    for (let end = frames.length - 1; end >= lag && pairs.length < 4; end--) {
      const start = end - lag, dt = frames[end].t - frames[start].t;
      if (dt >= ORTHO_MIN_DT - 1e-9 && dt <= maxInterval + 1e-9) pairs.push({start, end, dt});
    }
    return pairs;
  };
  let short = [], fastLag = 1;
  for (; fastLag <= frames.length - 2; fastLag++) {
    short = toPairs(fastLag, ORTHO_MAX_DT);
    if (short.length >= 2) break;
  }
  if (!ptv && short.length < 2) {
    result.ortho_gate_reason = 'TIME_TOO_SHORT';
    return result;
  }
  const dt = orthoMedianInterval(short.map(p => p.dt));
  let long = [], longDt = 0;
  for (let lag = Math.min(4, frames.length - 2); lag > fastLag; lag--) {
    const candidate = toPairs(lag, .133);
    const interval = orthoMedianInterval(candidate.map(p => p.dt));
    if (candidate.length >= 2 && interval > 1.5 * dt) {
      long = candidate;
      longDt = interval;
      break;
    }
  }
  result.dt = dt;
  result.candidate_intervals_s = [...short, ...long].map(p => p.dt);
  let centers;
  const images = frames.map(frame => orthoResample(frame, grid, calibration, w, h, hw, hh, () => centers ??= orthoPixelCenters(grid, calibration)));
  const currentImage = images.at(-1);
  const calToCurrent = composeMotion(current.transform || identityMotion, inverseMotion(calibration.anchorTransform || identityMotion));
  const screen = (x, y) => {
    const p = orthoProject(grid, x, y);
    return transformPoint(calToCurrent, p.x, p.y);
  };
  const projection = (frame,x,y) => {
    const p=orthoProject(grid,x,y);
    return transformPoint(composeMotion(frame.transform||identityMotion,inverseMotion(calibration.anchorTransform||identityMotion)),p.x,p.y);
  };
  const eligible=new Map();
  const half = radius, range = search;
  function pivCell(cell, input, allowLong) {
    const {row,column,x_m:xM,y_m:yM,x,y}=cell, p={x,y};
    const gx=(column+1)*grid.pixelStep,gy=(row+1)*grid.pixelStep;
    let pairs = short, interval = dt;
    let peak = orthoEnsemblePeak(short, input, gx, gy, grid, half, range, dt);
    if (allowLong && long.length >= 2 && (!peak.reason && Math.hypot(peak.dx, peak.dy) < 1.25)) {
      const longer = orthoEnsemblePeak(long, input, gx, gy, grid, half, range, longDt);
      if (!longer.reason && Math.hypot(longer.dx/longDt - peak.dx/dt, longer.dy/longDt - peak.dy/dt) * dt < 1.1) {
        peak = longer; pairs = long; interval = longDt;
      }
    }
    if (peak.reason) return {reason:peak.reason};
    const back = orthoEnsemblePeak(pairs, input, gx, gy, grid, half, range, interval, peak);
    if (back.reason || Math.hypot(peak.dx + back.dx, peak.dy + back.dy) > 1.5) {
      return {reason:'forward_backward'};
    }
    const vx = peak.dx * grid.gsd / interval, vy = peak.dy * grid.gsd / interval;
    const end = screen(xM + vx*interval, yM + vy*interval);
    const priorFrame = frames[pairs[0].start], base = orthoProject(grid, xM, yM);
    const prior = transformPoint(composeMotion(priorFrame.transform || identityMotion, inverseMotion(calibration.anchorTransform || identityMotion)), base.x, base.y);
    const dx = end.x - p.x, dy = end.y - p.y, length = Math.hypot(dx,dy);
    const halfCell = grid.pixelStep * grid.gsd / 2;
    const corners = [[-1,-1],[1,-1],[1,1],[-1,1]].map(([a,b]) => screen(xM + a*halfCell, yM + b*halfCell));
    return {
      ...p, x_m: xM, y_m: yM, row, column, vx, vy, speed: Math.hypot(vx, vy), metric_valid: true,
      dx, dy, raw_dx: end.x-prior.x, raw_dy: end.y-prior.y, from_x: prior.x, from_y: prior.y,
      score: peak.score, peak_margin: peak.peak_margin, pixel_speed: length / interval, dt_s: interval, from_t_s: priorFrame.t,
      image_direction_deg: length > .15 ? flowDirection(dx,-dy) : null,
      metric_direction_deg: Math.hypot(peak.dx, peak.dy) > .15 ? flowDirection(vx,vy) : null,
      window_px: 2*half+1, method: ORTHO_FLOW_PROFILE, temporal_support: peak.support, screen_cell: corners,
    };
  }
  for (let row = 0; row < grid.rows; row++) for (let column = 0; column < grid.cols; column++) {
    const gx = (column+1) * grid.pixelStep, gy = (row+1) * grid.pixelStep, index = gy * grid.width + gx;
    if (!currentImage.valid[index] || (!ptv&&!short.some(pair => images[pair.start].valid[index]))) continue;
    if (ptv&&!orthoPatchFits(currentImage,gx,gy,4,grid)) continue;
    const xM = grid.minX + gx * grid.gsd, yM = grid.minY + gy * grid.gsd;
    const p = screen(xM, yM);
    const cell={x:p.x,y:p.y,x_m:xM,y_m:yM,row,column,reason:'low_texture'};
    result.eligible++;
    if (ptv) eligible.set(row*grid.cols+column,cell);
    if (pure||short.length<2) continue;
    const value=pivCell(cell,images,true);
    if (value.reason) {
      cell.reason=value.reason;
      rejected.push(cell);
    } else vectors.push(value);
  }
  if (ptv) {
    result.sampling_mode='ortho_multiframe_ptv';
    const trackImages=trackFrames.map(frame=>orthoResample(frame.ptvOriginal||frame,grid,calibration,w,h,hw,hh,
      ()=>centers??=orthoPixelCenters(grid,calibration)));
    let foreground;
    const recover=(!pure&&short.length>=2)?cell=>{
      if (!foreground) {
        const residuals=ptvResidual(images);
        foreground=images.map((f,i)=>({...f,values:residuals[i]}));
      }
      return pivCell(cell,foreground,false);
    }:null;
    return fillPtvFlow(result,profile,grid,screen,eligible,trackFrames,trackImages,projection,recover);
  }
  const outliers = new Set(orthoNormalizedMedianOutliers(vectors, 0.1 * grid.gsd / dt));
  for (const v of outliers) rejected.push({x: v.x, y: v.y, x_m: v.x_m, y_m: v.y_m, row: v.row, column: v.column, reason: 'NMT_OUTLIER', reason_code: 309});
  result.vectors = vectors.filter(v => !outliers.has(v));
  return result;
}
function flowRegimeResult(result, history, waterDepthM, speedMS) {
  const trusted = result.calibrated && result.vectors.filter(v => Number.isFinite(v.speed)).length >= Math.max(3, result.eligible * .4);
  const speed = trusted ? (speedMS === undefined ? medianFlowSpeed(result.vectors) : speedMS) : null;
  return analyzeFlowRegime(result.calibrated ? result.vectors : [], {
    history, waterDepthM, speedMS: speed, spacingM: result.ortho_grid?.spacing_m ?? null,
  });
}
function medianFlowSpeed(vectors) {
  const values = vectors.map(v => v.speed).filter(Number.isFinite).sort((a, b) => a-b);
  return values.length ? (values[values.length >> 1] + values[(values.length-1) >> 1]) / 2 : null;
}

function computeGlareMetrics(gray,region,w,h,threshold=250){
  if(!gray||!region||!(w>0&&h>0))return {glare_ratio:0,glare_pixels:0,water_pixels:0,threshold};
  const mask=regionMask(region,w,h);
  let water=0,glare=0;
  for(let i=0;i<w*h;i++){
    if(!mask[i])continue;
    water++;
    if(gray[i]>=threshold)glare++;
  }
  return {glare_ratio:water?glare/water:0,glare_pixels:glare,water_pixels:water,threshold};
}
function computeBedlockRatio(vectors,metric){
  const list=(vectors||[]).filter(v=>metric?Number.isFinite(v.speed):Number.isFinite(v.pixel_speed));
  if(!list.length)return 0;
  let slow=0;
  for(const v of list){
    if(metric?v.speed<0.15:v.pixel_speed<2.0)slow++;
  }
  return slow/list.length;
}
function regionBounds(region,w,h,pad=20){
  let x0=w-1,y0=h-1,x1=0,y1=0,any=false;
  if(region?.mask){
    const mask=region.mask;
    for(let y=0;y<h;y++)for(let x=0;x<w;x++){
      if(mask[y*w+x]){any=true;if(x<x0)x0=x;if(x>x1)x1=x;if(y<y0)y0=y;if(y>y1)y1=y;}
    }
  }else if(Array.isArray(region?.polygon)&&region.polygon.length){
    for(const p of region.polygon){
      any=true;
      if(p.x<x0)x0=Math.floor(p.x);if(p.x>x1)x1=Math.ceil(p.x);
      if(p.y<y0)y0=Math.floor(p.y);if(p.y>y1)y1=Math.ceil(p.y);
    }
  }
  if(!any)return {x0:0,y0:0,x1:w-1,y1:h-1};
  return {x0:Math.max(0,x0-pad),y0:Math.max(0,y0-pad),x1:Math.min(w-1,x1+pad),y1:Math.min(h-1,y1+pad)};
}
function buildTemporalMedianBackground(frames,w,h,region,pad=20){
  const bg=new Uint8Array(w*h);
  if(!Array.isArray(frames)||!frames.length)return bg;
  const {x0,y0,x1,y1}=regionBounds(region,w,h,pad);
  const n=frames.length,buf=new Uint8Array(n);
  const ts=frames.map(f=>f.transform||identityMotion);
  const imgs=frames.map(f=>f.gray);
  for(let y=y0;y<=y1;y++)for(let x=x0;x<=x1;x++){
    let count=0;
    for(let k=0;k<n;k++){
      const t=ts[k];
      const rx=Math.round(t.a*x-t.b*y+t.tx),ry=Math.round(t.b*x+t.a*y+t.ty);
      if(rx>=0&&rx<w&&ry>=0&&ry<h)buf[count++]=imgs[k][ry*w+rx];
    }
    if(!count)continue;
    for(let a=1;a<count;a++){
      const key=buf[a];let b=a-1;
      while(b>=0&&buf[b]>key){buf[b+1]=buf[b];b--;}
      buf[b+1]=key;
    }
    const cMid=count>>1;
    bg[y*w+x]=(count&1)?buf[cMid]:((buf[cMid-1]+buf[cMid]+1)>>1);
  }
  return bg;
}
function applyTemporalDebed(gray,bgAnchor,transform,w,h,region,gain=1.5,pad=20,bgW=w,bgH=h,bgScaleX=1,bgScaleY=1){
  const out=new Uint8Array(gray);
  if(!bgAnchor||!gray)return out;
  const inv=inverseMotion(transform||identityMotion);
  const {x0,y0,x1,y1}=regionBounds(region,w,h,pad);
  const ia=inv.a/bgScaleX,ib=inv.b/bgScaleX,itx=inv.tx/bgScaleX;
  const ja=inv.b/bgScaleY,jb=inv.a/bgScaleY,ity=inv.ty/bgScaleY;
  const needInterp=bgScaleX!==1||bgScaleY!==1;
  for(let y=y0;y<=y1;y++){
    const rowOff=y*w;
    for(let x=x0;x<=x1;x++){
      const bx=ia*x-ib*y+itx,by=ja*x+jb*y+ity;
      if(bx<0||bx>bgW-1||by<0||by>bgH-1)continue;
      let bgVal;
      if(needInterp){
        const i=bx|0,j=by|0,i1=i<bgW-1?i+1:i,j1=j<bgH-1?j+1:j,u=bx-i,v=by-j,b0=j*bgW+i,b1=j1*bgW+i;
        bgVal=(1-u)*(1-v)*bgAnchor[b0]+u*(1-v)*bgAnchor[b0+(i1-i)]+(1-u)*v*bgAnchor[b1]+u*v*bgAnchor[b1+(i1-i)];
      }else{
        bgVal=bgAnchor[Math.round(by)*bgW+Math.round(bx)];
      }
      const idx=rowOff+x;
      const val=Math.round(128+(gray[idx]-bgVal)*gain);
      out[idx]=val<0?0:(val>255?255:val);
    }
  }
  return out;
}

const PTV_FLOW_PROFILE = 'ortho_klt_ptv_v1';
const HYBRID_FLOW_PROFILE = 'ortho_ptv_piv_hybrid_v1';
const isPtvProfile = profile => profile === PTV_FLOW_PROFILE || profile === HYBRID_FLOW_PROFILE;
const isOrthoProfile = profile => profile === ORTHO_FLOW_PROFILE || isPtvProfile(profile);
const orthoHistoryLimit = profile => isPtvProfile(profile) ? 15 : 7;
const ptvMedian = values => {
  values.sort((a,b) => a-b);
  return (values[(values.length-1)>>1]+values[values.length>>1])/2;
};
const ptvDistance = (a,b) => Math.hypot(a.x-b.x,a.y-b.y);
const ptvSpeed = v => Math.hypot(v.vx,v.vy);

function ptvPyramid(pixels,w,h) {
  const levels=[];
  const clamp=(x,max)=>Math.min(max-1,Math.max(0,x));
  const weights=[1,4,6,4,1];
  let image=Float32Array.from(pixels);
  while (true) {
    const dx=new Float32Array(w*h), dy=new Float32Array(w*h);
    for (let y=0;y<h;y++) for (let x=0;x<w;x++) {
      dx[y*w+x]=(image[y*w+clamp(x+1,w)]-image[y*w+clamp(x-1,w)])*.5;
      dy[y*w+x]=(image[clamp(y+1,h)*w+x]-image[clamp(y-1,h)*w+x])*.5;
    }
    levels.push({w,h,image,dx,dy});
    if (levels.length===3 || Math.min(w,h)<20) return levels;
    const nw=(w+1)>>1, nh=(h+1)>>1, horizontal=new Float32Array(nw*h);
    for (let y=0;y<h;y++) for (let x=0;x<nw;x++) {
      let sum=0;
      for (let k=-2;k<=2;k++) sum+=weights[k+2]*image[y*w+clamp(2*x+k,w)];
      horizontal[y*nw+x]=sum/16;
    }
    image=new Float32Array(nw*nh);
    for (let y=0;y<nh;y++) for (let x=0;x<nw;x++) {
      let sum=0;
      for (let k=-2;k<=2;k++) sum+=weights[k+2]*horizontal[clamp(2*y+k,h)*nw+x];
      image[y*nw+x]=sum/16;
    }
    w=nw;h=nh;
  }
}
function ptvCorners(level,frame,grid,occupied) {
  const {w,h,dx,dy}=level, pitch=w+1, count=pitch*(h+1);
  const xx=new Float64Array(count), xy=new Float64Array(count), yy=new Float64Array(count);
  for (let y=0;y<h;y++) for (let x=0;x<w;x++) {
    const p=y*w+x, i=(y+1)*pitch+x+1, a=dx[p], b=dy[p];
    xx[i]=a*a+xx[i-1]+xx[i-pitch]-xx[i-pitch-1];
    xy[i]=a*b+xy[i-1]+xy[i-pitch]-xy[i-pitch-1];
    yy[i]=b*b+yy[i-1]+yy[i-pitch]-yy[i-pitch-1];
  }
  const scores=new Float64Array(w*h), peaks=[];
  let max=0;
  for (let y=4;y<h-4;y++) for (let x=4;x<w-4;x++) {
    if (!orthoPatchFits(frame,x,y,4,grid)) continue;
    const a=(y-3)*pitch+x-3,b=a+7,c=a+7*pitch,d=c+7;
    const X=xx[d]-xx[c]-xx[b]+xx[a], Y=yy[d]-yy[c]-yy[b]+yy[a], Z=xy[d]-xy[c]-xy[b]+xy[a];
    const score=(X+Y-Math.hypot(X-Y,2*Z))/2;
    scores[y*w+x]=score; max=Math.max(max,score);
  }
  const threshold=Math.max(196,max*.015);
  for (let y=4;y<h-4;y++) for (let x=4;x<w-4;x++) {
    const i=y*w+x;
    if (scores[i]<threshold) continue;
    let local=true;
    for (let v=-1;v<=1;v++) for (let u=-1;u<=1;u++) {
      const j=i+v*w+u;
      if (scores[j]>scores[i] || (scores[j]===scores[i]&&j<i)) local=false;
    }
    if (local) peaks.push(i);
  }
  peaks.sort((a,b)=>scores[b]-scores[a]||a-b);
  const selected=[];
  for (const i of peaks) {
    if (selected.length+occupied.length>=240) break;
    const x=i%w,y=Math.floor(i/w);
    const nearby=p=>(p.x-x)**2+(p.y-y)**2<64;
    if (!occupied.some(nearby)&&!selected.some(nearby)) selected.push({x,y});
  }
  return selected;
}
function ptvSample(image,w,h,x,y) {
  x=Math.max(0,Math.min(w-1,x)); y=Math.max(0,Math.min(h-1,y));
  const ix=Math.floor(x),iy=Math.floor(y),jx=Math.min(w-1,ix+1),jy=Math.min(h-1,iy+1);
  const u=x-ix,v=y-iy,a=image[iy*w+ix],b=image[iy*w+jx],c=image[jy*w+ix],d=image[jy*w+jx];
  return (1-v)*(a+u*(b-a))+v*(c+u*(d-c));
}
function ptvLk(from,to,point,ref,gx,gy) {
  let dx=0,dy=0;
  for (let k=from.length-1;k>=0;k--) {
    const a=from[k],b=to[k],{w,h}=a,x=point.x/(1<<k),y=point.y/(1<<k);
    dx*=2;dy*=2;
    let xx=0,xy=0,yy=0,i=0;
    for (let v=-7;v<=7;v++) for (let u=-7;u<=7;u++,i++) {
      ref[i]=ptvSample(a.image,w,h,x+u,y+v);
      gx[i]=ptvSample(a.dx,w,h,x+u,y+v); gy[i]=ptvSample(a.dy,w,h,x+u,y+v);
      xx+=gx[i]*gx[i];xy+=gx[i]*gy[i];yy+=gy[i]*gy[i];
    }
    const det=xx*yy-xy*xy;
    if (det<1 || (xx+yy-Math.hypot(xx-yy,2*xy))/450<.08) {
      if (k===0) return null;
      continue;
    }
    for (let iteration=0;iteration<20;iteration++) {
      const tx=x+dx,ty=y+dy;
      if (tx< -2 || ty< -2 || tx>w+1 || ty>h+1) {
        if (k===0) return null;
        dx=dy=0;break;
      }
      let ex=0,ey=0;i=0;
      for (let v=-7;v<=7;v++) for (let u=-7;u<=7;u++,i++) {
        const error=ref[i]-ptvSample(b.image,w,h,tx+u,ty+v);
        ex+=gx[i]*error;ey+=gy[i]*error;
      }
      const sx=(yy*ex-xy*ey)/det,sy=(xx*ey-xy*ex)/det;
      dx+=sx;dy+=sy;
      if (sx*sx+sy*sy<=.03*.03) break;
    }
  }
  return {x:point.x+dx,y:point.y+dy};
}
function ptvChannel(frames,images,channel,grid,foreground) {
  const tracks=[], n=frames.length, minSteps=n===3?2:3;
  const ref=new Float64Array(225),gx=new Float64Array(225),gy=new Float64Array(225);
  for (let i=0;i<n;i++) {
    if (i>0) for (const track of tracks) {
      if (!track.active) continue;
      const p=track.points.at(-1),q=ptvLk(channel[i-1],channel[i],p,ref,gx,gy);
      const back=q&&orthoPatchFits(images[i],Math.round(q.x),Math.round(q.y),2,grid)
        ? ptvLk(channel[i],channel[i-1],q,ref,gx,gy):null;
      const error=back?ptvDistance(p,back):2;
      if (error<=1) {track.points.push(q);track.fb=Math.max(track.fb,error);}
      else track.active=false;
    }
    if (i!==0&&(i!==(n>>1)||n-i<=minSteps)) continue;
    const occupied=tracks.filter(t=>t.active).map(t=>t.points.at(-1));
    for (const p of ptvCorners(channel[i][0],images[i],grid,occupied)) tracks.push({first:i,points:[p],fb:0,active:true});
  }
  const motions=[];
  for (const {first,points,fb} of tracks) {
    const n=points.length,start=frames[first].t;
    if (n<=minSteps || frames[first+n-1].t-start<.018) continue;
    let path=0,sumSpeed=0,sumSpeed2=0,sumT=0,sumTT=0,x=0,y=0,xt=0,yt=0;
    for (let i=0;i<n;i++) {
      const p=points[i],t=frames[first+i].t-start;
      x+=p.x;y+=p.y;sumT+=t;sumTT+=t*t;xt+=t*p.x;yt+=t*p.y;
      if (i) {
        const d=ptvDistance(p,points[i-1]),stepSpeed=d/(frames[first+i].t-frames[first+i-1].t);
        path+=d;sumSpeed+=stepSpeed;sumSpeed2+=stepSpeed*stepSpeed;
      }
    }
    const length=ptvDistance(points[0],points.at(-1)),straightness=path>1e-3?length/path:1;
    if ((foreground&&length<.5)||(path>1.2&&straightness<.85)) continue;
    const mean=sumSpeed/(n-1),cv=mean>0?Math.sqrt(Math.max(0,sumSpeed2/(n-1)-mean*mean))/mean:0;
    const denom=sumTT-sumT*sumT/n;
    if ((path>1.8&&cv>.50)||denom<=1e-12) continue;
    motions.push({x:x/n,y:y/n,vx:(xt-x*sumT/n)*grid.gsd/denom,vy:(yt-y*sumT/n)*grid.gsd/denom,
      length,straightness,fb,steps:n-1});
  }
  return motions;
}
function ptvFilterMotion(motion,step) {
  return motion.filter(m=>{
    const neighbors=motion.filter(q=>q!==m&&ptvDistance(q,m)<=step*1.5);
    if (neighbors.length<4) return true;
    const xs=neighbors.map(q=>q.vx),ys=neighbors.map(q=>q.vy),x=ptvMedian(xs),y=ptvMedian(ys);
    return Math.hypot((m.vx-x)/(ptvMedian(xs.map(v=>Math.abs(v-x)))+.08),
      (m.vy-y)/(ptvMedian(ys.map(v=>Math.abs(v-y)))+.08))<=2.5;
  });
}
function ptvResidual(images) {
  const size=images[0].values.length,n=images.length;
  const raw=images.map(f=>Uint8Array.from(f.values,Math.round));
  const fg=raw.map(()=>new Uint8Array(size)),values=new Uint8Array(n);
  for (let i=0;i<size;i++) {
    for (let j=0;j<n;j++) values[j]=raw[j][i];
    values.sort();
    const twice=values[(n-1)>>1]+values[n>>1];
    for (let j=0;j<n;j++) fg[j][i]=Math.max(0,Math.min(255,128+2*raw[j][i]-twice));
  }
  return fg;
}
function ptvTracks(frames,images,grid) {
  if (frames.length<3) return new Map();
  const {width:w,height:h,pixelStep:step}=grid;
  const raw=images.map(f=>Uint8Array.from(f.values,Math.round)),fg=ptvResidual(images);
  const track=(data,foreground)=>ptvChannel(frames,images,data.map(f=>ptvPyramid(f,w,h)),grid,foreground);
  const rawMotion=track(raw,false);
  let b=ptvFilterMotion(track(fg,true),step);
  if (frames.length>7) {
    const moving=rawMotion.filter(m=>m.length>=.6&&m.steps>=5&&m.straightness>=.85&&ptvSpeed(m)>=.015);
    const slow=moving.filter(m=>ptvSpeed(m)<.15);
    const agreement=ptvDirectionalConsistency(slow.map(m=>({vx:m.vx/ptvSpeed(m),vy:m.vy/ptvSpeed(m)})));
    if (slow.length>=8&&slow.length>=.60*moving.length&&agreement>=.70) {
      b=b.filter(m=>!slow.some(r=>ptvDistance(m,r)<6));
    }
  }
  let count=0,dirX=0,dirY=0;
  const foregroundSpeeds=[];
  for (const m of b) {
    const speed=ptvSpeed(m);
    if (speed<.06||m.straightness<.85) continue;
    foregroundSpeeds.push(speed);
    count++;dirX+=m.vx/speed;dirY+=m.vy/speed;
  }
  const suppressBed=count>=6&&Math.hypot(dirX,dirY)>=.6*count;
  const staticCutoff=suppressBed?Math.min(.15,Math.max(.035,.45*ptvMedian(foregroundSpeeds))):0;
  const a=rawMotion.filter(m=>{
    const speed=ptvSpeed(m);
    return !(suppressBed&&speed<=staticCutoff)&&!b.some(f=>ptvDistance(m,f)<4&&
      Math.hypot(m.vx-f.vx,m.vy-f.vy)<Math.max(.04,.3*speed));
  });
  const buckets=new Map();
  const motion=suppressBed?ptvFilterMotion([...a,...b],step):[...ptvFilterMotion(a,step),...b];
  for (const m of motion) {
    const col=Math.floor(m.x/step+.5)-1,row=Math.floor(m.y/step+.5)-1;
    if (col<0||col>=grid.cols||row<0||row>=grid.rows) continue;
    const key=row*grid.cols+col;
    if (!buckets.has(key)) buckets.set(key,[]);
    buckets.get(key).push(m);
  }
  const cells=new Map();
  for (const [key,bucket] of buckets) {
    const accepted=[],x=[],y=[];
    let steps=0,fb=0,moving=0,straightness=0,dx=0,dy=0;
    bucket.sort((a,b)=>b.steps-a.steps);
    for (const m of bucket) {
      if (accepted.some(p=>ptvDistance(p,m)<4)) continue;
      accepted.push(m);x.push(m.vx);y.push(m.vy);
      steps=Math.max(steps,m.steps);fb=Math.max(fb,m.fb);
      const speed=ptvSpeed(m);
      if (m.length>=.6&&speed>=.015&&m.straightness>=.85) {
        moving++;straightness+=m.straightness;dx+=m.vx/speed;dy+=m.vy/speed;
      }
    }
    cells.set(key,{vx:ptvMedian(x),vy:ptvMedian(y),tracks:x.length,steps,fb,moving,
      straightness:moving?straightness/moving:0,coherence:moving?Math.hypot(dx,dy)/moving:0});
  }
  return cells;
}
function ptvDirectionalConsistency(vectors) {
  let x=0,y=0,total=0;
  for (const v of vectors) if (Number.isFinite(v.vx)&&Number.isFinite(v.vy)) {
    x+=v.vx;y+=v.vy;total+=ptvSpeed(v);
  }
  return total?Math.min(1,Math.hypot(x,y)/total):0;
}
function fillPtvFlow(result,profile,grid,screen,eligible,allFrames,allImages,projection,recover) {
  let frames=allFrames.slice(-7),images=allImages.slice(-7);
  let tracks=ptvTracks(frames,images,grid);
  if (allFrames.length>7) {
    const moving=[...tracks.values()].filter(t=>t.moving);
    if (moving.filter(t=>ptvSpeed(t)>=.15).length*2<=moving.length) {
      frames=allFrames;images=allImages;tracks=ptvTracks(frames,images,grid);
    }
  }
  const key=v=>v.row*grid.cols+v.column;
  const piv=new Map(result.vectors.map(v=>[key(v),v]));
  const motion=[], slow=[];
  for (const [k,t] of tracks) if (eligible.has(k)&&t.moving&&t.coherence>=.65&&ptvSpeed(t)>=.015) {
    if (ptvSpeed(t)>=.06) motion.push(t);
    else if (t.steps>=5) slow.push(t);
  }
  const consistent=items=>ptvDirectionalConsistency(items.map(v=>({vx:v.vx/ptvSpeed(v),vy:v.vy/ptvSpeed(v)})));
  const slowFlow=slow.length>=Math.max(4,Math.ceil(.15*eligible.size))&&consistent(slow)>=.70;
  const protect=piv.size>=4&&result.vectors.filter(v=>v.speed<=.03).length>=.8*piv.size&&!slowFlow&&
    (motion.length<.15*eligible.size||consistent(motion)<.50);
  const dir=motion.reduce((u,v)=>({x:u.x+v.vx/ptvSpeed(v),y:u.y+v.vy/ptvSpeed(v)}),{x:0,y:0});
  const dirNorm=Math.hypot(dir.x,dir.y);
  const fast=motion.filter(v=>ptvSpeed(v)>=.15);
  const enoughMotion=fast.length>=Math.max(6,Math.ceil(.08*eligible.size));
  const pivSlow=result.vectors.filter(v=>v.speed<.15).length;
  let shared=0, slowerPiv=0;
  if (recover&&!protect&&enoughMotion) {
    for (const [k,q] of piv) {
      const t=tracks.get(k), s=t?ptvSpeed(t):0;
      if (!t?.moving||t.coherence<.65||t.straightness<.85||s<.20) continue;
      shared++;
      if (q.speed<.15||q.vx*t.vx+q.vy*t.vy<.60*s*s) slowerPiv++;
    }
  }
  const halfLock=enoughMotion&&dirNorm>=.85*motion.length&&ptvMedian(motion.map(ptvSpeed))>=.50&&
    ((piv.size>0&&pivSlow>=.15*piv.size)||(shared>=4&&slowerPiv>=.25*shared));
  const recoverBed=recover&&!protect&&enoughMotion&&(halfLock||
    (dirNorm>=.70*motion.length&&(piv.size<.35*eligible.size||pivSlow>=.40*piv.size)));
  const fieldX=recoverBed&&halfLock?ptvMedian(fast.map(v=>v.vx)):0;
  const fieldY=recoverBed&&halfLock?ptvMedian(fast.map(v=>v.vy)):0;
  const neighborRadius=halfLock?4:2;
  const interval=allFrames.at(-1).t-allFrames.at(-2).t;
  const use=[], rejected=[];
  for (const [k,cell] of eligible) {
    let q=piv.get(k);
    const neighborX=[],neighborY=[];
    if (recoverBed) {
      for (let dy=-neighborRadius;dy<=neighborRadius;dy++) for (let dx=-neighborRadius;dx<=neighborRadius;dx++) {
        const row=cell.row+dy,col=cell.column+dx;
        if (dx*dx+dy*dy>neighborRadius*neighborRadius||row<0||row>=grid.rows||col<0||col>=grid.cols) continue;
        const v=tracks.get(row*grid.cols+col);
        if (!v?.moving||v.coherence<.65||ptvSpeed(v)<.15) continue;
        neighborX.push(v.vx);neighborY.push(v.vy);
      }
    }
    let u=neighborX.length>=2?ptvMedian(neighborX):0,v=neighborY.length>=2?ptvMedian(neighborY):0;
    if (Math.hypot(u,v)<.15) {u=fieldX;v=fieldY;}
    const reference=Math.hypot(u,v);
    const coherentWithPtv=p=>reference>=.15?(p.vx*u+p.vy*v)/reference>=.80*reference:p.speed>=.15;
    const t=tracks.get(k),s=t?ptvSpeed(t):0;
    const strongTrack=t?.moving&&t.steps>=4&&t.straightness>=.85&&t.coherence>=.65&&s>=.15;
    const rescue=q&&!protect&&strongTrack&&(q.speed<.15||q.speed<.60*s);
    if (recoverBed&&!rescue&&(!q||!coherentWithPtv(q))) {
      const v=recover(cell);
      if (coherentWithPtv(v)&&(v.vx*dir.x+v.vy*dir.y)>=.65*v.speed*dirNorm) q=v;
    }
    const slowSupport=t&&t.moving&&t.steps>=5&&s>=.015&&s<.15&&t.coherence>=.70;
    if (recoverBed&&!rescue&&q&&!coherentWithPtv(q)&&!slowSupport) {
      q=null;
      cell.reason='temporal_disagreement';
    }
    if (!t||(protect&&(s>.03||q?.speed<=.03))||(recoverBed&&s<.15&&!slowSupport)) {
      if (q) use.push({...q,source:'piv_only'});
      else rejected.push(cell);
      continue;
    }
    const lagging=q&&halfLock&&q.speed<.85*s;
    const weight=q&&!rescue?(strongTrack?Math.min(.80,(lagging ? .65 : .50)+.10*t.tracks):Math.min(.70,.35+.10*t.tracks)):1;
    const vx=weight*t.vx+(1-weight)*(q?.vx??0),vy=weight*t.vy+(1-weight)*(q?.vy??0);
    const end=screen(cell.x_m+vx*interval,cell.y_m+vy*interval);
    const prior=projection(allFrames.at(-2),cell.x_m,cell.y_m);
    const dx=end.x-cell.x,dy=end.y-cell.y, length=Math.hypot(dx,dy),speed=Math.hypot(vx,vy);
    const halfCell=grid.pixelStep*grid.gsd/2;
    const corners=[[-1,-1],[1,-1],[1,1],[-1,1]].map(([x,y])=>screen(cell.x_m+x*halfCell,cell.y_m+y*halfCell));
    const {reason,...coordinates}=cell;
    use.push({...coordinates,vx,vy,speed,metric_valid:true,dx,dy,raw_dx:end.x-prior.x,raw_dy:end.y-prior.y,
      from_x:prior.x,from_y:prior.y,score:q&&!rescue?q.score:1-t.fb/2,peak_margin:q?.peak_margin??null,
      pixel_speed:length/interval,dt_s:interval,from_t_s:allFrames.at(-2).t,
      image_direction_deg:length>.15?flowDirection(dx,-dy):null,metric_direction_deg:speed>=.05?flowDirection(vx,vy):null,
      window_px:15,method:profile,temporal_support:t.steps,screen_cell:corners,ptv_tracks:t.tracks,
      source:rescue?'bedlock_rescued':q?'fused':'ptv_only'});
  }
  const outliers=new Set(orthoNormalizedMedianOutliers(use,.1*grid.gsd/(result.dt||interval)));
  for (const v of outliers) rejected.push({...eligible.get(key(v)),reason:'NMT_OUTLIER',reason_code:309});
  result.vectors=use.filter(v=>!outliers.has(v));
  result.rejected=rejected;
  result.dt ||= interval;
  for (const v of result.vectors) result.source_breakdown[v.source]++;
  const bedlock=computeBedlockRatio(result.vectors,true), rdir=ptvDirectionalConsistency(result.vectors);
  const speed=result.vectors.length>=Math.max(4,.4*result.eligible)?medianFlowSpeed(result.vectors):null;
  const withheld=speed>NEAR_ZERO_THRESHOLD_M_S&&bedlock>=.70&&rdir<.50;
  result.ptv_quality={frames_tracked:frames.length,static_reflection_protected:protect,bedlock_ratio:bedlock,
    direction_consistency:rdir,bedlock_withheld:withheld,measurement_state:speed===null||withheld?'UNABLE_TO_MEASURE_WITHHELD':
      speed<=NEAR_ZERO_THRESHOLD_M_S?'MEASURED_NEAR_ZERO':'MEASURED_FLOW'};
  return result;
}
