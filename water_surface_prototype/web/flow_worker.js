'use strict';
importScripts('/flow_math.js','/flow_regime.js','/flow_adaptive.js');
let anchor,w,h,hw,hh,lowCanvas,highCanvas,lowCtx,highCtx,bgHistory=[],lastBgSampleTime=null,cachedBgLow=null;
let orthoHistory=[], regimeHistory=[], orthoContext=null, lastOrthoTime=null;
function resetBackground(){
  bgHistory=[];lastBgSampleTime=null;cachedBgLow=null;
}
function sampleBackground(frames){
  for(const f of frames){
    if(!f)continue;
    if(lastBgSampleTime!==null&&f.t<lastBgSampleTime-.15)resetBackground();
    if(lastBgSampleTime!==null&&f.t-lastBgSampleTime<.30)continue;
    bgHistory.push({gray:f.gray,transform:f.transform});
    if(bgHistory.length>9)bgHistory.shift();
    lastBgSampleTime=f.t;
    cachedBgLow=null;
  }
}
function setup(data){
  ({anchor,w,h,hw,hh}=data);anchor={...anchor,transform:anchor.transform||identityMotion};
  resetBackground();
  orthoHistory=[];regimeHistory=[];orthoContext=null;lastOrthoTime=null;
  lowCanvas=new OffscreenCanvas(w,h);lowCtx=lowCanvas.getContext('2d',{willReadFrequently:true});
  highCanvas=new OffscreenCanvas(hw,hh);highCtx=highCanvas.getContext('2d',{willReadFrequently:true});
}
function scaleMotion(t,sx,sy){
  return {a:t.a,b:t.b,tx:t.tx*sx,ty:t.ty*sy};
}
function scaleRegion(region,sx,sy){
  if(region?.polygon?.length)return {polygon:region.polygon.map(p=>({x:p.x*sx,y:p.y*sy})),mask:null};
  return {polygon:[],mask:null};
}
function gray(pixels){
  const out=new Uint8Array(pixels.length/4);
  for(let i=0,j=0;i<out.length;i++,j+=4)out[i]=.299*pixels[j]+.587*pixels[j+1]+.114*pixels[j+2];
  return out;
}
function decode(item){
  if(item.frame){
    try{lowCtx.drawImage(item.frame,0,0,w,h);highCtx.drawImage(item.frame,0,0,hw,hh);}
    finally{item.frame.close();}
  }else{
    highCtx.putImageData(new ImageData(new Uint8ClampedArray(item.pixels),hw,hh),0,0);
    lowCtx.drawImage(highCanvas,0,0,w,h);
  }
  return {t:item.t,gray:gray(lowCtx.getImageData(0,0,w,h).data),high:gray(highCtx.getImageData(0,0,hw,hh).data)};
}
function analyzeBatch(data){
  const started=performance.now(),decoded=data.frames.map(decode),frames=[];
  const orthographic = isOrthoProfile(data.flowProfile);
  const historyLimit=orthoHistoryLimit(data.flowProfile);
  const preprocessMode=data.preprocessMode==='temporal_median'?'temporal_median':'raw';
  const reference=data.ref,calibration=data.calibration;
  const context = orthographic ? JSON.stringify([data.flowProfile,preprocessMode, calibration?.homography, calibration?.anchorTransform, calibration?.poseMode]) : null;
  if (orthoContext !== context) {
    orthoContext = context; orthoHistory = []; regimeHistory = []; lastOrthoTime = null;
  }
  // Use a single prediction per batch to avoid basing the anchor on a failed
  // or stale intermediate frame. Each pose is fitted to the original banks.
  for(const frame of decoded){
    const pose=estimateMotion(anchor,frame.gray,w,h);
    if(!pose){frames.push(null);continue;}
    const region=warpRegion(anchor.region,pose.transform,w,h);
    frames.push({...frame,transform:pose.transform,region,pose});
  }
  const current=frames.at(-1),t=decoded.at(-1).t;
  if(preprocessMode==='temporal_median'){
    if(lastBgSampleTime!==null&&t<lastBgSampleTime-.15)resetBackground();
    sampleBackground(frames);
  }
  if (orthographic) orthoHistory = [...orthoHistory, ...frames].slice(-historyLimit);
  if(!current)return {kind:'rejected',t,reason:'岸上定位暂时不足'};
  if(regionMask(current.region,w,h).reduce((s,v)=>s+v,0)<anchor.area*.6)return {kind:'lost',t,reason:'原水域已大幅离开画面，请重新圈选'};
  anchor.transform=current.transform;
  const stabilizedHistory = orthographic ? orthoHistory.map(f => f && evaluateMetricPose(f.pose, [], w, h, calibration, null, false).ok ? f : null) : null;
  const window = orthographic ? orthoFrameWindow(current, stabilizedHistory.slice(0,-1),historyLimit) : null;
  const priors=orthographic ? window.frames.slice(0,-1) : frames.slice(0,-1).filter(Boolean).filter(f=>t-f.t>=.018&&t-f.t<=.3);
  if(!orthographic&&!priors.length)return {kind:'initializing',t,motion:current.pose,region:current.region,transform:current.transform,reason:'等待有效配对帧'};
  const glare=computeGlareMetrics(current.gray,current.region,w,h,250);
  const preferred=priors.length ? priors.reduce((a,b)=>Math.abs(t-a.t-.067)<Math.abs(t-b.t-.067)?a:b) : current;
  const relative=composeMotion(current.transform,inverseMotion(preferred.transform)),moved=maxMotion(relative,w,h);
  let refCheckOk=false;
  if(reference&&(!calibration||(calibration.mode!=='gcp4'&&!calibration.homography))){
    const match=track(reference.gray,current.gray,reference.x,reference.y,w,h);
    refCheckOk=!!match&&Math.hypot(match.dx,match.dy)===0;
  }
  const poseGate=evaluateMetricPose(current.pose,priors.map(f=>f.transform),w,h,calibration,reference,refCheckOk);
  let currentUse=current,priorsUse=orthographic ? stabilizedHistory.slice(0,-1) : priors,preprocessStatus='off';
  if(preprocessMode==='temporal_median'){
    if(bgHistory.length>=5){
      const sx=hw/w,sy=hh/h;
      if(!cachedBgLow)cachedBgLow=buildTemporalMedianBackground(bgHistory,w,h,anchor.region,20);
      const debed=f=>{
        if(f._debedCache&&f._debedCache.bg===cachedBgLow)return f._debedCache.out;
        const fHighRegion=scaleRegion(f.region,sx,sy);
        if(!fHighRegion.polygon.length){
          const b=regionBounds(f.region,w,h,0);
          fHighRegion.polygon=[{x:b.x0*sx,y:b.y0*sy},{x:b.x1*sx,y:b.y0*sy},{x:b.x1*sx,y:b.y1*sy},{x:b.x0*sx,y:b.y1*sy}];
        }
        const out={
          ...f,ptvOriginal:f,
          gray:applyTemporalDebed(f.gray,cachedBgLow,f.transform,w,h,f.region,1.5,20),
          high:applyTemporalDebed(f.high,cachedBgLow,scaleMotion(f.transform,sx,sy),hw,hh,fHighRegion,1.5,Math.ceil(20*Math.max(sx,sy)),w,h,sx,sy),
        };
        f._debedCache={bg:cachedBgLow,out};
        return out;
      };
      currentUse=debed(current);
      priorsUse=priorsUse.map(f=>f && debed(f));
      preprocessStatus='active';
    }else{
      preprocessStatus='warming_up';
    }
  }else{
    cachedBgLow=null;
  }
  const result=adaptiveFlow(currentUse,priorsUse,w,h,hw,hh,reference,calibration,poseGate.ok,poseGate.reason,data.flowProfile);
  result.pose_gate=poseGate;
  result.glare=glare;
  result.preprocess_mode=preprocessMode;
  result.preprocess_status=preprocessStatus;
  result.preprocess_frames=preprocessMode==='temporal_median'?bgHistory.length:0;
  result.bedlock_ratio=computeBedlockRatio(result.vectors,result.calibrated);
  result.motion={...current.pose,relative,pair_displacement_px:moved,mode:moved>.5?'compensated':'stationary'};
  if (orthographic || data.waterDepthM > 0) {
    if (lastOrthoTime !== null && (t <= lastOrthoTime || t - lastOrthoTime > 1 || window?.cutAt > lastOrthoTime)) regimeHistory = [];
    result.flow_regime = flowRegimeResult(result, regimeHistory, data.waterDepthM);
    if (orthographic && result.eligible && result.vectors.length >= Math.max(3, result.eligible * .4)) {
      regimeHistory = [...regimeHistory, result.vectors].slice(-4);
    }
    if (orthographic) lastOrthoTime = t;
  }
  result.processing_ms=performance.now()-started;
  result.analysis_resolution={low_w:w,low_h:h,high_w:hw,high_h:hh};
  result.flow_profile=data.flowProfile||'baseline';
  return {kind:'result',t,region:current.region,transform:current.transform,result};
}
self.onmessage=e=>{
  const data=e.data;
  try{
    if(data.type==='init'){setup(data);self.postMessage({kind:'ready'});return;}
    if(data.type==='analyze')self.postMessage(analyzeBatch(data));
  }catch(error){self.postMessage({kind:'error',reason:String(error.message||error)});}
};
