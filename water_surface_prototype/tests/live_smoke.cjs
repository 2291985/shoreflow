const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');
const crypto = require('node:crypto').webcrypto;
const nodes = new Map();
const drawingContext = () => new Proxy({getImageData(_x,_y,w,h){const data=new Uint8ClampedArray(w*h*4);for(let y=0;y<h;y++)for(let x=0;x<w;x++){const i=(y*w+x)*4;data.set(x>w*.3&&x<w*.7?[170,145,100,255]:[65,110,40,255],i);}return {data};}}, {get:(obj,key)=>obj[key]??(()=>{}),set:(obj,key,val)=>{obj[key]=val;return true;}});
const stub = () => ({getContext:drawingContext,addEventListener(){},removeEventListener(){},classList:{remove(){},add(){},toggle(){}},pause(){},load(){},removeAttribute(){},setAttribute(){},append(){},replaceChildren(){},value:''});
const sandbox = {
  document:{getElementById(id){if(!nodes.has(id))nodes.set(id,stub());return nodes.get(id);},createElement:stub},
  location:{search:''}, URLSearchParams, window:{addEventListener(){}}, navigator:{},
  atob,btoa,TextEncoder,TextDecoder,performance,
};
const script = fs.readFileSync(path.join(__dirname,'../web/live.js'),'utf8');
vm.createContext(sandbox);
vm.runInContext(fs.readFileSync(path.join(__dirname,'../web/water_segment.js'),'utf8'),sandbox);
vm.runInContext(fs.readFileSync(path.join(__dirname,'../web/flow_math.js'),'utf8'),sandbox);
vm.runInContext(fs.readFileSync(path.join(__dirname,'../web/flow_regime.js'),'utf8'),sandbox);
vm.runInContext(fs.readFileSync(path.join(__dirname,'../web/flow_adaptive.js'),'utf8'),sandbox);
vm.runInContext(script, sandbox);
const workerSandbox={importScripts(){},self:{},OffscreenCanvas:class {getContext(){return {};}}};
vm.createContext(workerSandbox);
for(const file of ['flow_math.js','flow_regime.js','flow_adaptive.js','flow_worker.js']){
  vm.runInContext(fs.readFileSync(path.join(__dirname,'../web',file),'utf8'),workerSandbox);
}
vm.runInContext(`
  const width=128,height=80;
  const region={polygon:[{x:5,y:5},{x:122,y:5},{x:122,y:74},{x:5,y:74}],mask:null};
  const init={anchor:{region},w:width,h:height,hw:width,hh:height};
  setup(init);
  const bed=Uint8Array.from({length:width*height},(_,i)=>i%2?90:150);
  const sequence=Array.from({length:91},(_,k)=>{
    const gray=new Uint8Array(bed),left=20+Math.floor(k/3);
    for(let y=24;y<40;y++)for(let x=left;x<left+12;x++)gray[y*width+x]+=48;
    return {t:k/30,gray,transform:identityMotion};
  });
  for(const [i,frame] of sequence.entries()){
    const previous=lastBgSampleTime;
    sampleBackground([frame]);
    if(previous!==null&&previous!==lastBgSampleTime&&lastBgSampleTime-previous<.30)throw Error('background spacing below 0.30 s');
    if(i===12&&bgHistory.length>=5)throw Error('background activated during warmup');
    if(i===42&&bgHistory.length<5)throw Error('background did not finish warmup');
  }
  if(bgHistory.length!==9)throw Error('background history did not reach nine frames');
  const first=sequence.find(frame=>frame.gray===bgHistory[0].gray);
  if(lastBgSampleTime-first.t<2.4||lastBgSampleTime-first.t>2.7)throw Error('background time span outside 2.4–2.7 s');
  const current=sequence.at(-1);
  const debedFixture=history=>applyTemporalDebed(current.gray,buildTemporalMedianBackground(history,width,height,region),identityMotion,width,height,region);
  const spaced=debedFixture(bgHistory),adjacent=debedFixture(sequence.slice(-7));
  const ripple=30*width+55,staticBed=60*width+90;
  if(spaced[ripple]-128<60||adjacent[ripple]!==128||spaced[staticBed]!==128)throw Error('stepped background failed to preserve slow ripple and suppress static bed');
  sampleBackground(sequence.slice(0,2));
  if(bgHistory.length!==1||lastBgSampleTime!==0||cachedBgLow!==null)throw Error('replay did not reset the background');
  setup(init);
  if(bgHistory.length||lastBgSampleTime!==null)throw Error('setup did not reset the background');
`,workerSandbox);
console.log('0.30 s stepped background: warmup, nine-frame span, slow ripple, static bed and replay reset passed');

vm.runInContext(`
  const w=160,h=120;
  let seed=123;
  const a=Uint8Array.from({length:w*h},()=>{seed=(Math.imul(seed,1664525)+1013904223)>>>0;return seed>>>24;});
  const b=new Uint8Array(w*h);
  for(let y=0;y<h;y++)for(let x=3;x<w;x++)b[y*w+x]=a[y*w+x-3];
  const m=track(a,b,70,60,w,h);
  if(!m||m.dx!==3||m.dy!==0)throw Error('translation mismatch');
  if(track(new Uint8Array(w*h),b,70,60,w,h)!==null)throw Error('flat texture accepted');
  const c={height:2,pitch:90,fov:90};
  const p=project(80,60,w,h,c),q=project(120,60,w,h,c);
  if(Math.abs(q[0]-p[0]-1)>1e-9)throw Error('geometry mismatch');
  if(project(80,0,w,h,{height:2,pitch:5,fov:90})!==null)throw Error('above horizon accepted');
  const polygon=[{x:20,y:20},{x:140,y:20},{x:140,y:100},{x:20,y:100}];
  if(!waterPatch(80,60,polygon)||waterPatch(23,60,polygon)||waterPatch(10,60,polygon))throw Error('water mask boundary failed');
  const rotated=project(80,100,w,h,{...c,roll:90});
  if(Math.abs(rotated[0]-q[0])>1e-9)throw Error('roll correction mismatch');
  work.width=w;work.height=h;waterPolygon=polygon;
  const output=analyze(a,b,.15);
  if(!output.vectors.length||output.vectors.some(v=>!waterPatch(v.x,v.y,polygon)||v.pixel_speed!==20))throw Error('masked point speed failed');
  const rgba=new Uint8Array(w*h*4);
  for(let y=0;y<h;y++)for(let x=0;x<w;x++){
    const i=(y*w+x)*4;rgba[i]=y<40?220:20;rgba[i+1]=y<40?150:70;rgba[i+2]=y<40?30:100;rgba[i+3]=255;
  }
  const mask=growWater(rgba,w,h,80,80);
  if(!maskPatch(80,80,mask,w,h)||maskPatch(80,42,mask,w,h)||mask[10*w+80])throw Error('seeded region failed');
  const river=new Uint8ClampedArray(w*h*4);
  for(let y=0;y<h;y++)for(let x=0;x<w;x++)river.set(x>=48&&x<112?(y<50?[232,222,180,255]:[164,139,100,255]):[55,100,35,255],(y*w+x)*4);
  const smart=segmentWater(river,w,h);
  if(!smart[20*w+80]||!smart[80*w+80]||smart[60*w+10]||smart[60*w+145])throw Error('bright water or vegetation segmentation failed');
  const repaired=segmentWater(river,w,h,[{x:80,y:60,water:true},{x:104,y:60,water:false}]);
  if(!repaired[60*w+80]||repaired[60*w+104]||!repaired[20*w+80])throw Error('positive/negative prompt or preservation failed');
  const varied=new Uint8Array(w*h);
  for(let y=0;y<h;y++)for(let x=0;x<w;x++){
    const shift=x<80?2:5;
    if(x>=shift)varied[y*w+x]=a[y*w+x-shift];
  }
  const local=analyze(a,varied,.15).vectors;
  if(!local.some(v=>v.dx===2)||!local.some(v=>v.dx===5))throw Error('local speeds collapsed');

  // A camera shift of +3 pixels and additional water motion of +2 pixels.
  const W=240,H=180;
  const first=Uint8Array.from({length:W*H},()=>{seed=(Math.imul(seed,1664525)+1013904223)>>>0;return seed>>>24;});
  const region={polygon:[{x:60,y:45},{x:180,y:45},{x:180,y:135},{x:60,y:135}],mask:null};
  function translated(camera,flow){
    const image=new Uint8Array(W*H);
    for(let y=0;y<H;y++)for(let x=camera+flow;x<W;x++){
      const dx=camera+(inside(x-camera,y,region.polygon)?flow:0);
      image[y*W+x]=first[y*W+x-dx];
    }
    return image;
  }
  const features=chooseStaticFeatures(first,region,W,H);
  if(!distributed(features,W,H))throw Error('insufficient synthetic bank features');
  const anchor={gray:first,region,features,transform:identityMotion,area:regionMask(region,W,H).reduce((s,v)=>s+v,0),source:'test'};
  const shifted=translated(3,2),estimated=estimateMotion(anchor,shifted,W,H);
  if(!estimated||Math.abs(estimated.transform.tx-3)>.01||estimated.rms>.01)throw Error('camera translation estimate failed');
  const shiftedRegion=warpRegion(region,estimated.transform,W,H);
  if(Math.abs(shiftedRegion.polygon[0].x-63)>.01)throw Error('mask motion failed');
  function enlarge(gray){const out=new Uint8Array(W*H*4);for(let y=0;y<H*2;y++)for(let x=0;x<W*2;x++)out[y*W*2+x]=gray[Math.floor(y/2)*W+Math.floor(x/2)];return out;}
  const stationaryFrame={gray:first,high:enlarge(first),region,transform:identityMotion,t:.067};
  const stationaryAdaptive=adaptiveFlow(stationaryFrame,[{...stationaryFrame,t:0},{...stationaryFrame,t:.033}],W,H,W*2,H*2,null,null,false);
  if(!stationaryAdaptive.vectors.length||stationaryAdaptive.vectors.some(v=>v.pixel_speed>.001||v.temporal_support!==2))throw Error('high resolution coordinate conversion produced false motion');
  const adaptive=adaptiveFlow({gray:shifted,high:enlarge(shifted),region:shiftedRegion,transform:estimated.transform,t:.067},[{...stationaryFrame,t:0}],W,H,W*2,H*2,null,null,false);
  if(!adaptive.vectors.length||adaptive.vectors.some(v=>Math.abs(v.dx-2)>.15||Math.abs(v.dy)>.15||v.dt_s!==.067))throw Error('adaptive camera compensation or point timestamp failed');
  if(adaptive.eligible!==adaptive.vectors.length+adaptive.rejected.length)throw Error('rejected point accounting failed');
  work.width=canvas.width=W;work.height=canvas.height=H;waterAnchor=anchor;waterPolygon=region.polygon;waterMask=null;
  waterPolygon=shiftedRegion.polygon;
  const cameraOnly=analyze(first,translated(3,0),.15,estimated.transform,region);
  if(!cameraOnly.vectors.length||cameraOnly.vectors.some(v=>v.pixel_speed>.01))throw Error('camera-only motion became a current');
  waterPolygon=region.polygon;
  processSample(first,0);processSample(first,.15);
  if(!latest||latest.motion.mode!=='stationary'||latest.vectors.some(v=>v.pixel_speed>.01))throw Error('stationary control failed');
  calibration=c;
  ref={x:features[0].x,y:features[0].y,gray:first,transform:identityMotion};
  processSample(first,.30);
  if(!latest.calibrated||!latest.vectors.some(v=>Number.isFinite(v.speed)))throw Error('fixed metric mode failed');
  processSample(shifted,.45);
  if(!latest||latest.calibrated||calibration||latest.motion.mode!=='compensated')throw Error('moving metric was not invalidated');
  if(!latest.vectors.length||latest.vectors.some(v=>Math.abs(v.dx-2)>.01||Math.abs(v.dy)>.01))throw Error('camera compensation failed');
  const shiftedAgain=translated(6,4);
  processSample(shiftedAgain,.60);
  if(!latest||!latest.vectors.length||latest.vectors.some(v=>Math.abs(v.dx-2)>.01))throw Error('continued moving compensation failed');
  processSample(new Uint8Array(W*H),.75);
  if(waterAnchor||latest)throw Error('unreliable scene was not rejected');
  const t={a:Math.cos(.03),b:Math.sin(.03),tx:3,ty:-2};
  const correspondences=features.map(p=>{const q=transformPoint(t,p.x,p.y);return {...p,u:q.x,v:q.y};});
  correspondences[0].u+=13;correspondences[1].v-=9;
  const fit=robustMotion(correspondences,W,H);
  if(!fit||Math.abs(fit.transform.b-t.b)>1e-6||Math.abs(fit.transform.tx-3)>1e-6)throw Error('robust rotation fit failed');
  const composed=composeMotion(t,inverseMotion(t));
  if(maxMotion(composed,W,H)>1e-8)throw Error('transform inverse failed');
  const angle=.025,rot={a:Math.cos(angle),b:Math.sin(angle),tx:0,ty:0};
  const center=transformPoint(rot,W/2,H/2);rot.tx=W/2-center.x;rot.ty=H/2-center.y;
  const reverse=inverseMotion(rot),rotatedImage=new Uint8Array(W*H);
  for(let y=0;y<H;y++)for(let x=0;x<W;x++){
    const q=transformPoint(reverse,x,y),i=Math.floor(q.x),j=Math.floor(q.y);
    if(i<0||j<0||i>=W-1||j>=H-1)continue;
    const u=q.x-i,v=q.y-j;
    rotatedImage[y*W+x]=(1-u)*(1-v)*first[j*W+i]+u*(1-v)*first[j*W+i+1]+(1-u)*v*first[(j+1)*W+i]+u*v*first[(j+1)*W+i+1];
  }
  const rotatedFit=estimateMotion({...anchor,transform:identityMotion},rotatedImage,W,H);
  if(!rotatedFit||Math.abs(rotatedFit.angle-angle*180/Math.PI)>0.6)throw Error('small image rotation not tracked');
  const movedMask=warpRegion({polygon:[],mask:regionMask(region,W,H)},{a:1,b:0,tx:3,ty:2},W,H).mask;
  if(!movedMask[47*W+63]||movedMask[45*W+60])throw Error('binary mask tracking failed');

  // P2: 4-point coplanar GCP homography + multi-bank compensated metric mode tests
  if(calibrateHomography({water_plane_confirmed:false,control_points:rectGcpControls([{x:60,y:45},{x:180,y:45},{x:180,y:135},{x:60,y:135}],6,4.5)},W,H).reason!=='CAL_UNVERIFIED')throw Error('unconfirmed GCP accepted');
  if(calibrateHomography({water_plane_confirmed:true,control_points:rectGcpControls([{x:-5,y:45},{x:180,y:45},{x:180,y:135},{x:60,y:135}],6,4.5)},W,H).reason!=='CAL_OUTSIDE_DOMAIN')throw Error('out-of-domain GCP accepted');
  if(calibrateHomography({water_plane_confirmed:true,control_points:rectGcpControls([{x:60,y:45},{x:180,y:45},{x:90,y:70},{x:60,y:135}],6,4.5)},W,H).reason!=='CAL_DEGENERATE')throw Error('concave GCP accepted');
  const obliqueCal=calibrateHomography({
    water_plane_confirmed:true,
    control_points:[
      {image_px:[40,150],world_m:[0,0]},
      {image_px:[200,150],world_m:[4,0]},
      {image_px:[160,40],world_m:[4,4]},
      {image_px:[80,40],world_m:[0,4]},
    ]
  },W,H,{poseMode:'compensated'});
  if(!obliqueCal.ok)throw Error('valid oblique GCP rejected: '+obliqueCal.reason);
  if(projectHomography(10,10,obliqueCal)!==null)throw Error('outside-controls pixel projected');
  const near0=projectHomography(100,150,obliqueCal),near1=projectHomography(120,150,obliqueCal);
  const far0=projectHomography(100,40,obliqueCal),far1=projectHomography(110,40,obliqueCal);
  if(!near0||!near1||!far0||!far1||Math.abs((near1[0]-near0[0])-0.5)>1e-6||Math.abs((far1[0]-far0[0])-0.5)>1e-6)throw Error('perspective GCP projection mismatch');
  // Bank-stabilized compensated 4-point GCP on +3 px camera drift + +2 px water displacement
  work.width=canvas.width=W;work.height=canvas.height=H;waterAnchor={...anchor,transform:identityMotion};waterPolygon=region.polygon;waterMask=null;ref=undefined;
  const rectCal=applyGcpCalibration(rectGcpControls([{x:60,y:45},{x:180,y:45},{x:180,y:135},{x:60,y:135}],6,4.5),{poseMode:'compensated',anchorTransform:identityMotion});
  if(!rectCal.ok)throw Error('rect GCP calibration failed');
  processSample(first,0);processSample(shifted,.2);
  if(!latest||!latest.calibrated||!calibration||latest.calibration_mode!=='gcp4'||latest.pose_mode!=='compensated')throw Error('compensated gcp4 metric mode failed on camera shift');
  // +2 px in 120 px (= 6 m) => 0.10 m in 0.2 s => 0.50 m/s
  if(!latest.vectors.length||latest.vectors.some(v=>!v.metric_valid||Math.abs(v.vx-0.5)>0.02||Math.abs(v.vy)>0.02))throw Error('compensated gcp4 velocity mismatch');
  const adaptiveGcp=adaptiveFlow({gray:shifted,high:enlarge(shifted),region:shiftedRegion,transform:estimated.transform,t:.2},[{...stationaryFrame,t:0}],W,H,W*2,H*2,null,rectCal,true,'OK');
  if(!adaptiveGcp.calibrated||!adaptiveGcp.vectors.some(v=>v.metric_valid&&Math.abs(v.vx-0.5)<0.02))throw Error('adaptiveFlow gcp4 compensation failed');
  const zoomGate=evaluateMetricPose({transform:identityMotion,scale:1.02,angle:0,rms:.05},[identityMotion],W,H,rectCal,null,false);
  if(zoomGate.ok||zoomGate.reason!=='CAL_CONFIGURATION_CHANGED'||!zoomGate.invalidate)throw Error('zoom gate did not invalidate calibration');
  const bigShiftGate=evaluateMetricPose({transform:{a:1,b:0,tx:15,ty:0},scale:1,angle:0,rms:.05},[identityMotion],W,H,rectCal,null,false);
  if(bigShiftGate.ok||bigShiftGate.reason!=='CAMERA_MOVED'||bigShiftGate.invalidate)throw Error('excessive compensated shift gate wrong');
  const fixedGcp=calibrateHomography({water_plane_confirmed:true,control_points:rectGcpControls([{x:60,y:45},{x:180,y:45},{x:180,y:135},{x:60,y:135}],6,4.5)},W,H,{poseMode:'fixed'});
  const fixedMoveGate=evaluateMetricPose({transform:{a:1,b:0,tx:3,ty:0},scale:1,angle:0,rms:.05},[identityMotion],W,H,fixedGcp,null,false);
  if(fixedMoveGate.ok||fixedMoveGate.reason!=='CAMERA_MOVED'||!fixedMoveGate.invalidate)throw Error('fixed gcp4 did not reject 3 px drift');
  calibration=undefined;waterAnchor=undefined;latest=undefined;
`,sandbox);
assert.ok(true);
console.log('live matching, projection, moving mask, camera compensation and reject states: passed');

// Reproduce the paused-video/confirmed-selection failure with a media element
// that never advances until play() is explicitly called.
const video = nodes.get('video');
let playCalls = 0, seekTime = 0;
const handlers = new Map();
Object.assign(video,{
  videoWidth:1920,videoHeight:1080,duration:36.16,readyState:2,paused:true,ended:false,
  play(){playCalls++;this.paused=false;return Promise.resolve();},
  pause(){this.paused=true;},requestVideoFrameCallback(){return 1;},cancelVideoFrameCallback(){},
  addEventListener(name,cb){handlers.set(name,cb);},removeEventListener(name){handlers.delete(name);}
});
Object.defineProperty(video,'currentTime',{get:()=>seekTime,set(value){seekTime=value;video.ended=false;queueMicrotask(()=>handlers.get('seeked')?.());}});
const sessions=new Map();
sandbox.crypto=crypto;
sandbox.setTimeout=setTimeout;
sandbox.clearTimeout=clearTimeout;
sandbox.fetch=async (url,options)=>{
  const body=options.body?JSON.parse(options.body):null;
  if(url==='/api/live-sessions'&&body)sessions.set(body.id,{metadata:body.metadata,samples:[]});
  if(url==='/api/live-sessions'&&!body)return {ok:true,json:async()=>({sessions:[...sessions].map(([id,s])=>({id,source:s.metadata.source,started_at:s.metadata.started_at,saved:s.samples.length}))})};
  if(url.endsWith('/samples')){
    const id=url.split('/')[3],s=sessions.get(id);s.samples.push(...body.samples);
    return {ok:true,json:async()=>({saved:s.samples.length})};
  }
  return {ok:true,json:async()=>({})};
};
vm.runInContext(`
  (async()=>{
    await begin('synthetic-video.mp4',generation);
    if(!video.paused)throw Error('import must wait paused for water selection');
    if(!drawing||!assisted||!proposedMask?.some(Boolean)||$('assistControls').hidden)throw Error('automatic first-frame water candidate missing');
    work.width=canvas.width=W;work.height=canvas.height=H;
    savedSelection={...anchor,transform:identityMotion,t:0};
    await startAnalysis(savedSelection);
    if(video.paused||!activeRun)throw Error('confirmation did not start playback');
    const run1=activeRun;
    lastMediaTime=.15;processSample(shifted,.15);
    if(!latest?.vectors.length||run1.frames!==1)throw Error('valid frame not automatically recorded');
    if($('overlaySummary').hidden||!$('overlaySummary').textContent.includes('px/s'))throw Error('flow summary missing or uncalibrated unit wrong');
    if(!$('recordBadge').textContent.includes('自动记录中'))throw Error('automatic recording indicator missing');
    const beforeRedraw=run1.next;
    $('heatmap').onchange();
    if(run1.next!==beforeRedraw)throw Error('overlay toggling duplicated the dataset');
    video.currentTime=8;video.ended=true;video.pause();
    await restartAnalysis();
    if(video.paused||video.currentTime!==0||activeRun.id===run1.id||!run1.closed)throw Error('restart did not rewind and create new recording');
    finishRun('test_complete');
    const autoId=visibleRun.id;
    $('manualBank').checked=true;
    prepareBankSelection({...anchor,transform:identityMotion,t:0});
    if(!video.paused||activeRun||!bankPicking||!$('finishBank').disabled)throw Error('manual reference selection did not pause');
    canvas.getBoundingClientRect=()=>({left:0,top:0,width:W,height:H});
    canvas.onclick({clientX:120,clientY:90});
    if(bankDraft.length!==0)throw Error('water point accepted as stationary reference');
    for(const p of [[30,25],[200,25],[30,150]])canvas.onclick({clientX:p[0],clientY:p[1]});
    if(!$('finishBank').disabled)throw Error('fewer than four manual points accepted');
    canvas.onclick({clientX:30,clientY:25});
    if(bankDraft.length!==3)throw Error('duplicate reference accepted');
    canvas.onclick({clientX:200,clientY:150});
    if($('finishBank').disabled||bankDraft.length!==4)throw Error('four distributed manual references rejected');
    $('finishBank').onclick();
    await Promise.resolve();
    if(video.paused||bankPicking||!activeRun||activeRun.metadata.reference_source!=='manual'||activeRun.metadata.static_features.length!==4)throw Error('manual reference run did not start and record coordinates');
    const manualId=activeRun.id;
    lastMediaTime=.15;processSample(shifted,.15);
    if(latest?.motion.reference_source!=='manual'||latest.vectors.length===0||latest.vectors.some(v=>Math.abs(v.dx-2)>.01))throw Error('manual camera compensation wrong');
    finishRun('manual_complete');
    // Mobile landscape HUD: drawers start collapsed, toggle mutually exclusively, auto-collapse on context selection
    if(!$('drawerTools').hidden||!$('drawerData').hidden||!$('contextBar').hidden||!$('pointBar').hidden)throw Error('HUD panels did not start collapsed');
    $('toggleTools').onclick();
    if($('drawerTools').hidden||!$('drawerData').hidden)throw Error('tools drawer did not open exclusively');
    $('toggleData').onclick();
    if(!$('drawerTools').hidden||$('drawerData').hidden)throw Error('data drawer did not swap exclusively');
    setDrawing(true);
    if($('contextBar').hidden||!$('drawerData').hidden)throw Error('drawing did not close drawer and open context bar');
    setDrawing(false);
    if(!$('contextBar').hidden)throw Error('ending drawing did not hide context bar');
    $('toggleMinimal').onclick();
    if(!minimalHud||$('restoreHud').hidden)throw Error('minimal HUD toggle failed');
    $('restoreHud').onclick();
    if(minimalHud||!$('restoreHud').hidden)throw Error('minimal HUD restore failed');
    gcpPicking=true;syncSelectionControls();
    if($('contextBar').hidden||$('gcpActions').hidden)throw Error('GCP picking context bar missing');
    $('cancelGcp').onclick();
    if(gcpPicking||!$('contextBar').hidden)throw Error('cancelGcp did not clean state');
    return [run1.id,autoId,manualId];
  })()
`,sandbox).then(async ids=>{
  await new Promise(r=>setTimeout(r,20));
  assert.equal(playCalls,3);
  assert.equal(sessions.size,3);
  assert.ok(sessions.get(ids[0]).samples.some(s=>s.status==='analyzed'&&s.vectors.length));
  assert.equal(sessions.get(ids[0]).samples.at(-1).status,'finished');
  assert.equal(sessions.get(ids[1]).samples[0].status,'initializing');
  assert.equal(sessions.get(ids[2]).metadata.reference_source,'manual');
  assert.ok(sessions.get(ids[2]).samples.some(s=>s.status==='analyzed'&&s.motion.reference_source==='manual'));
  console.log('paused import, restart, automatic recording and four-point manual bank selection: passed');
  let sent=[],closed=0,terminated=0;
  sandbox.Worker=class{postMessage(data){sent.push(data);}terminate(){terminated++;}};
  sandbox.OffscreenCanvas=class{};
  sandbox.VideoFrame=class{close(){closed++;}};
  vm.runInContext(`
    activeRun={pending:[]};startFrameLoop();workerReady=true;
    for(let i=0;i<5;i++)captureSample(i/30);
    if(!dispatchBatch()||!workerBusy||frameBuffer.length)throw Error('first worker batch was not sent');
    // Simulate a CPU-bound worker while hours of video frames arrive. Only the
    // five newest frames may remain in memory, regardless of video length.
    for(let i=5;i<10005;i++){captureSample(i/30);dispatchBatch();}
    if(frameBuffer.length!==5||droppedFrames!==9995)throw Error('long-video buffer not bounded');
    workerBusy=false;
    if(!dispatchBatch()||frameBuffer.length)throw Error('latest frame batch did not replace backlog');
    captureSample(10005/30);stopFrameLoop();activeRun=null;
  `,sandbox);
  assert.equal(sent.length,3);
  assert.equal(sent[1].frames.length,5);
  assert.equal(sent[2].frames.at(-1).t,10004/30);
  assert.equal(closed,9996);
  assert.equal(terminated,1);
  console.log('adaptive flow, zero-motion, point rejection and 10,000-frame bounded scheduler: passed');

  // Ticket 005: glare metrics, temporal median bed removal, audit receipts, site GCP templates & new HUD toggles
  await vm.runInContext(`
    (async()=>{
      // 1. Default baseline toggles start false
      if($('shallowDebed').checked||$('glareOverlay').checked||$('outdoorMode').checked)throw Error('new toggles must default off');

      // 2. Glare metrics on water region
      const gw=80,gh=60,greg={polygon:[{x:10,y:10},{x:70,y:10},{x:70,y:50},{x:10,y:50}],mask:null};
      const darkImg=new Uint8Array(gw*gh).fill(90);
      if(computeGlareMetrics(darkImg,greg,gw,gh,250).glare_ratio!==0)throw Error('zero glare failed');
      const halfGlare=new Uint8Array(darkImg);
      for(let y=10;y<50;y++)for(let x=40;x<70;x++)halfGlare[y*gw+x]=254;
      const gRes=computeGlareMetrics(halfGlare,greg,gw,gh,250);
      if(gRes.glare_ratio<=0.4||gRes.glare_ratio>=0.65)throw Error('mixed glare ratio wrong: '+gRes.glare_ratio);

      // 3. Temporal median background subtraction suppresses static pebbles and enhances moving ripples
      const tw=120,th=90,treg={polygon:[{x:15,y:15},{x:105,y:15},{x:105,y:75},{x:15,y:75}],mask:null};
      const bed=new Uint8Array(tw*th);
      for(let y=0;y<th;y++)for(let x=0;x<tw;x++)bed[y*tw+x]=((x*17+y*31)%2===0)?55:195;
      const seq=[];
      for(let k=0;k<7;k++){
        const img=new Uint8Array(bed);
        // Translating water ripple stripe +4 px per step across static high-contrast bed
        const rx=30+k*4;
        for(let y=28;y<44;y++)for(let x=rx;x<rx+10;x++)if(x<105)img[y*tw+x]=Math.min(255,img[y*tw+x]+45);
        seq.push({gray:img,transform:identityMotion});
      }
      const bg=buildTemporalMedianBackground(seq,tw,th,treg,8);
      const d0=applyTemporalDebed(seq[5].gray,bg,identityMotion,tw,th,treg,1.5,8);
      const d1=applyTemporalDebed(seq[6].gray,bg,identityMotion,tw,th,treg,1.5,8);
      // Outside active stripe on static bed, residuals should be near flat 128 -> track rejects static bed!
      if(track(d0,d1,30,62,tw,th)!==null)throw Error('static bed was not suppressed by temporal debed');
      // On outside bank, pixels outside bbox must stay untouched
      if(d0[2*tw+2]!==bed[2*tw+2])throw Error('bank pixels were altered by debed');

      // 4. Audit receipts: PASS_METRIC, WITHHELD_REJECTED (strict null), PASS_PREVIEW_UNSCALED + 64-hex SHA256
      const okSample={calibrated:true,pose_gate:{ok:true},eligible:4,coverage:0.75,glare:{glare_ratio:0.02},bedlock_ratio:0.0,motion:{rms:0.25},preprocess_mode:'raw',vectors:[
        {x:20,y:20,dx:3,dy:0,vx:1.10,vy:0.0,speed:1.10,pixel_speed:15,metric_direction_deg:0},
        {x:40,y:20,dx:3,dy:0,vx:1.20,vy:0.0,speed:1.20,pixel_speed:15,metric_direction_deg:0},
        {x:60,y:20,dx:3,dy:0,vx:1.30,vy:0.0,speed:1.30,pixel_speed:15,metric_direction_deg:0}
      ],rejected:[{x:80,y:20,reason:'low_correlation'}]};
      const rOk=buildAuditReceipt([okSample,okSample,okSample],{source:'VGC8_test',calibration_mode:'gcp4',pose_mode:'compensated'});
      if(rOk.verdict!=='PASS_METRIC'||Math.abs(rOk.summary.speed_m_s-1.2)>1e-4||rOk.rejection_counts.low_correlation!==3)throw Error('PASS_METRIC receipt failed');

      const badSample={...okSample,coverage:0.15,pose_gate:{ok:false}};
      const rBad=buildAuditReceipt([badSample,badSample],{source:'VGC8_bad',calibration_mode:'gcp4'});
      if(rBad.verdict!=='WITHHELD_REJECTED'||rBad.summary.speed_m_s!==null||!rBad.withhold_reason)throw Error('WITHHELD_REJECTED leaked numeric speed');

      const vectors=[1,2,3,4].map((speed,x)=>({x,y:10,speed,metric_valid:true}));
      const noise=[0,1,2,3].map(i=>({x:i+10,y:10,speed:30,metric_valid:true}));
      const intermittent=Array.from({length:4},(_,i)=>({...okSample,eligible:10,coverage:.30,
        vectors:[...vectors.slice(i%2*2,i%2*2+2),noise[i]]}));
      const aggregated=buildAuditReceipt(intermittent);
      const a=aggregated.summary;
      if(aggregated.verdict!=='PASS_METRIC'||a.coverage_ratio!==.30||a.mean_frame_coverage_ratio!==.30||
        a.aggregated_coverage_ratio!==.40||a.supported_cells!==4||a.min_cell_support!==2||a.speed_m_s!==2.5)
        throw Error('intermittent flow did not pass on supported cells only');
      const lightlySupported=Array.from({length:23},(_,i)=>({...okSample,eligible:4,coverage:.75,
        vectors:i<2?okSample.vectors:[]}));
      const twoFrameNoise=buildAuditReceipt(lightlySupported);
      if(twoFrameNoise.verdict!=='WITHHELD_REJECTED'||twoFrameNoise.summary.min_cell_support!==5||
        twoFrameNoise.summary.supported_cells!==0)throw Error('20% minimum support was bypassed');
      const lowFlow=(speed,coherent)=>{
        const v=Array.from({length:4},(_,i)=>({x:i,y:10,speed,vx:speed*(coherent||i%2?1:-1),vy:0}));
        const s={...okSample,eligible:4,coverage:1,bedlock_ratio:1,vectors:v};
        return buildAuditReceipt(Array.from({length:7},(_,i)=>({...s,t:i*.1})));
      };
      if(lowFlow(.078,false).verdict!=='WITHHELD_REJECTED'||lowFlow(.118,true).summary.speed_m_s!==.118||
        lowFlow(.023,true).summary.speed_m_s!==.023)throw Error('lock veto or coherent slow-flow gate failed');
      const noiseOnly=buildAuditReceipt(intermittent.map((s,i)=>({...s,vectors:[noise[i],noise[i]]})));
      if(noiseOnly.verdict!=='WITHHELD_REJECTED'||noiseOnly.summary.speed_m_s!==null||noiseOnly.summary.supported_cells!==0)
        throw Error('same-frame duplicates counted as independent support');
      const zoomed=buildAuditReceipt(intermittent.map((s,i)=>({...s,vectors,
        pose_gate:{ok:i<2}})));
      if(zoomed.verdict!=='WITHHELD_REJECTED'||zoomed.summary.speed_m_s!==null||
        zoomed.summary.aggregated_coverage_ratio!==.40||zoomed.summary.pose_pass_ratio!==.50)
        throw Error('aggregation bypassed the 70% pose gate');

      const briefZoom=buildAuditReceipt([...intermittent,{...okSample,calibrated:false,eligible:10,coverage:0,vectors:[],
        pose_gate:{ok:false,reason:'CAL_CONFIGURATION_CHANGED'}}]);
      if(briefZoom.verdict!=='WITHHELD_REJECTED'||briefZoom.summary.speed_m_s!==null||
        briefZoom.summary.aggregated_coverage_ratio!==.40||briefZoom.summary.pose_pass_ratio!==.80)
        throw Error('brief zoom was masked by the steady-window pass ratios');

      const prevSample={...okSample,calibrated:false,vectors:[{x:20,y:20,dx:3,dy:0,pixel_speed:18,image_direction_deg:0},{x:40,y:20,dx:3,dy:0,pixel_speed:20,image_direction_deg:0},{x:60,y:20,dx:3,dy:0,pixel_speed:22,image_direction_deg:0}]};
      const rPrev=buildAuditReceipt([prevSample],{source:'preview'});
      if(rPrev.verdict!=='PASS_PREVIEW_UNSCALED'||rPrev.summary.speed_m_s!==null||rPrev.summary.pixel_speed_px_s!==20)throw Error('PASS_PREVIEW_UNSCALED receipt wrong');

      const h=await sha256Hex(JSON.stringify(rOk));
      if(!/^[0-9a-f]{64}$/.test(h))throw Error('invalid SHA-256 hex digest: '+h);

      // 5. GCP site template validation & mandatory re-confirmation
      if(parseGcpTemplate('{bad').ok)throw Error('invalid JSON template accepted');
      if(parseGcpTemplate(JSON.stringify({schema:'other'})).ok)throw Error('unknown schema accepted');
      $('gcpConfirmed').checked=true;
      const parsed=parseGcpTemplate(JSON.stringify({schema:'flow_vis_gcp4_site_v1',site_name:'Flume-A',shape:'rect',pose_mode:'compensated',width_m:4.2,height_m:3.5,image_px_4:[[40,150],[200,150],[160,40],[80,40]]}));
      if(!parsed.ok)throw Error('valid template rejected: '+parsed.reason);
      applyTemplateToForm(parsed.template);
      if($('gcpConfirmed').checked||$('gcpWidth').value!=='4.2')throw Error('template did not reset gcpConfirmed or populate width');

      // 6. CPL meter & outdoor mode toggles
      $('glareOverlay').checked=true;waterAnchor={transform:identityMotion};
      updateCplMeter({glare_ratio:0.12});
      if($('cplMeter').hidden||$('cplPercent').textContent!=='12.0%')throw Error('CPL meter failed to update');
      waterAnchor=undefined;$('glareOverlay').checked=false;
    })()
  `,sandbox);
  console.log('glare metrics, temporal debedding, audit receipts, SHA-256 and GCP template checks: passed');
  vm.runInContext('function near(actual, expected, tol=1e-9) { if(!Number.isFinite(actual)||Math.abs(actual-expected)>tol)throw Error("expected "+expected+", got "+actual); }',sandbox);
  const png=sandbox.btoa(Buffer.from(
    '89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c4890000000d49444154789c6360606060000000050001a5f645400000000049454e44ae426082','hex',
  ).toString('latin1'));
  sandbox.testPng='data:image/png;base64,'+png;
  const signed=vm.runInContext(String.raw`
    (()=>{
      if($('orthoEnsembleMode').checked||$('regimeOverlay').checked||waterDepth()!==null)throw Error('ticket 008 defaults');
      $('heatmap').checked=true;$('regimeOverlay').checked=true;$('regimeOverlay').onchange();
      if($('heatmap').checked)throw Error('regime overlay left the heatmap enabled');
      $('heatmap').checked=true;$('heatmap').onchange();
      if($('regimeOverlay').checked)throw Error('heatmap left the regime overlay enabled');
      $('calWaterDepthInput').value='1';$('calWaterDepthInput').oninput();
      if(waterDepth()!==1)throw Error('depth inputs did not sync from calibration');
      $('waterDepthInput').value='';$('waterDepthInput').oninput();
      if($('calWaterDepthInput').value!=='')throw Error('depth inputs did not sync from drawer');

      const plane=(field)=>Array.from({length:25},(_,i)=>{
        const row=Math.floor(i/5),column=i%5,x_m=column-2,y_m=row-2;
        const [vx,vy]=field(x_m,y_m);
        return {row,column,x_m,y_m,x:50+20*column,y:50+20*(4-row),vx,vy,speed:Math.hypot(vx,vy)};
      });
      const uniform=plane(()=>[1,0]),still=plane(()=>[0,0]);
      const regime=analyzeFlowRegime(uniform,{spacingM:1,waterDepthM:1,speedMS:1});
      if(regime.dominant_regime!=='mainstream'||regime.fractions.mainstream!==1||regime.hydraulic_regime!=='subcritical')throw Error('uniform field classification');
      near(regime.direction_consistency,1);near(regime.froude_number,1/Math.sqrt(9.81));
      for(const cell of regime.cells){near(cell.vorticity_s_inv,0);near(cell.divergence_s_inv,0);near(cell.q_rot_s_inv2,0);}
      const spinning=analyzeFlowRegime(plane((x,y)=>[-.6*y,.6*x]),{spacingM:1});
      if(spinning.dominant_regime!=='vortex'||spinning.vortex_count!==24||spinning.cells[12].regime!=='stagnant')throw Error('rigid-body vortex classification');
      for(const cell of spinning.cells){near(cell.vorticity_s_inv,1.2);near(cell.q_rot_s_inv2,.36);near(cell.divergence_s_inv,0);}
      if(spinning.cells[0].rotation!==1||spinning.froude_number!==null||spinning.hydraulic_regime!==null)throw Error('vortex rotation or null depth');
      const reverse=analyzeFlowRegime(plane((x,y)=>y>=1&&x>=0?[-.4,0]:[1,0]),{spacingM:1});
      if(reverse.dominant_regime!=='recirculation'||reverse.fractions.recirculation!==6/25||reverse.vortex_count!==0)throw Error('side cavity recirculation classification');
      const stagnant=analyzeFlowRegime(still,{spacingM:1});
      if(stagnant.fractions.stagnant!==1||stagnant.dominant_regime!=='stagnant')throw Error('stagnant classification');
      const missing=analyzeFlowRegime(uniform.filter(v=>v.row===2),{spacingM:1});
      if(missing.cells.some(cell=>cell.vorticity_s_inv!==null||cell.divergence_s_inv!==null||cell.q_rot_s_inv2!==null))throw Error('derivatives invented without orthogonal neighbors');
      const ti=analyzeFlowRegime(uniform,{spacingM:1,history:[plane(()=>[.8,0]),plane(()=>[1.2,0])]});
      near(ti.turbulence_intensity,Math.sqrt(.08/3));
      for(const [fr,type] of [[.899,'subcritical'],[.9,'critical'],[1.1,'critical'],[1.101,'supercritical']]){
        const output=analyzeFlowRegime(uniform,{waterDepthM:1,speedMS:fr*Math.sqrt(9.81)});
        near(output.froude_number,fr);
        if(output.hydraulic_regime!==type)throw Error('Fr boundary');
      }
      for(const [depth,speed] of [[1,null],[0,1],[-1,1],[null,1]]){
        const output=analyzeFlowRegime(uniform,{waterDepthM:depth,speedMS:speed});
        if(output.froude_number!==null||output.hydraulic_regime!==null)throw Error('invalid hydraulic inputs produced a value');
      }
      const spike=uniform.map((v,i)=>i===12?{...v,vx:6,vy:2}:v);
      const outliers=orthoNormalizedMedianOutliers(spike,.1);
      if(outliers.length!==1||outliers[0]!==spike[12])throw Error('NMT single-flypoint rejection');
      const vortexField=plane((x,y)=>[-.6*y,.6*x]);
      if(orthoNormalizedMedianOutliers(vortexField,.1).some(v=>v.row>0&&v.row<4&&v.column>0&&v.column<4))throw Error('NMT removed a smooth interior vortex');

      const w=180,h=134,points=[[10,122],[170,122],[170,10],[10,10]];
      const cal=calibrateHomography({water_plane_confirmed:true,control_points:rectGcpControls(points,8,5.6)},w,h);
      if(!cal.ok)throw Error('planar synthetic calibration');
      const mask=new Uint8Array(w*h).fill(1),region={polygon:[],mask};
      let seed=18437;
      const draw=()=>{seed=(Math.imul(1664525,seed)+1013904223)>>>0;return seed>>>24;};
      const texture=Uint8Array.from({length:w*h},draw);
      const frames=Array.from({length:6},(_,k)=>{
        const gray=new Uint8Array(w*h);
        for(let y=0;y<h;y++)for(let x=0;x<w;x++){
          const j=(y-k+h)%h,i=(x-2*k+w)%w;
          gray[y*w+x]=k===5?.65*texture[j*w+i]+.35*draw():texture[j*w+i];
        }
        return {t:k/30,gray,region,transform:identityMotion};
      });
      const measure=(latest,priors,calibration=cal)=>adaptiveFlow(latest,priors,w,h,w,h,null,calibration,true,null,ORTHO_FLOW_PROFILE);
      const observed=measure(frames.at(-1),frames.slice(0,-1));
      if(observed.vectors.length<15||observed.ortho_grid.width>512||observed.vectors.some(v=>v.temporal_support<3))throw Error('orthographic ensemble support: '+JSON.stringify(observed.rejected));
      near(observed.ortho_grid.gsd_m_per_px,.05);near(observed.ortho_grid.spacing_m,1.1);
      near(medianSorted(observed.vectors.map(v=>v.vx)),3,.05);near(medianSorted(observed.vectors.map(v=>v.vy)),-1.5,.05);
      if(observed.vectors.some(v=>v.dy<=0)||observed.vectors[0].screen_cell.length!==4)throw Error('image/metric Y or overlay corners');
      // A 60 fps source is continuous, while 1/60 s is too short for a match.
      const fastRecording=frames.map((frame,k)=>({...frame,t:k/60}));
      const highFps=measure(fastRecording.at(-1),fastRecording.slice(0,-1));
      if(highFps.vectors.length<15||highFps.candidate_intervals_s.some(dt=>dt<.018))throw Error('60 fps source could not select a legal longer lag');
      near(highFps.dt,1/30);
      near(medianSorted(highFps.vectors.map(v=>v.vx)),6,.1);
      near(medianSorted(highFps.vectors.map(v=>v.vy)),-3,.1);
      const noCal=measure(frames.at(-1),frames.slice(0,-1),null);
      if(noCal.calibrated||noCal.vectors.length||noCal.ortho_gate_reason!=='CAL_UNVERIFIED')throw Error('ortho without GCP leaked vectors');
      const gap=measure({...frames.at(-1),t:frames[4].t+.15},frames.slice(0,-1));
      if(gap.vectors.length||gap.ortho_gate_reason!=='TIME_GAP')throw Error('VFR break crossed: '+gap.ortho_gate_reason);
      const rewind=measure({...frames.at(-1),t:frames[4].t},frames.slice(0,-1));
      if(rewind.vectors.length||rewind.ortho_gate_reason!=='TIME_NON_MONOTONIC')throw Error('nonmonotonic timestamps entered ensemble');

      const ow=240,oh=175,obliquePoints=[[22,151],[218,138],[176,26],[59,35]];
      const obliqueCal=calibrateHomography({water_plane_confirmed:true,control_points:rectGcpControls(obliquePoints,10,6)},ow,oh);
      if(!obliqueCal.ok)throw Error('oblique four-point calibration');
      const obliqueRegion={polygon:obliquePoints.map(([x,y])=>({x,y}))};
      const physicalTexture=Uint8Array.from({length:160*128},draw);
      function sampleTexture(u,v){
        const x=u/.09+12,y=v/.09+12,i=Math.floor(x),j=Math.floor(y),p=x-i,q=y-j;
        const a=physicalTexture[j*160+i],b=physicalTexture[j*160+i+1],c=physicalTexture[(j+1)*160+i],d=physicalTexture[(j+1)*160+i+1];
        return (1-q)*(a+(b-a)*p)+q*(c+(d-c)*p);
      }
      const obliqueFrames=[0,.032,.067,.1,.134,.166,.202].map((t,k)=>{
        const gray=new Uint8Array(ow*oh),transform={a:1,b:0,tx:k*.5,ty:k*-.25};
        for(let y=0;y<oh;y++)for(let x=0;x<ow;x++){
          const world=projectHomography(x-transform.tx,y-transform.ty,obliqueCal);
          if(world)gray[y*ow+x]=sampleTexture(world[0]-2.5*t,world[1]+1.5*t);
        }
        return {t,gray,transform,region:warpRegion(obliqueRegion,transform,ow,oh)};
      });
      const oblique=adaptiveFlow(obliqueFrames.at(-1),obliqueFrames.slice(0,-1),ow,oh,ow,oh,null,obliqueCal,true,'OK',ORTHO_FLOW_PROFILE);
      if(oblique.vectors.length<10||oblique.vectors.length<.7*oblique.eligible)throw Error('oblique VFR coverage too low');
      near(medianSorted(oblique.vectors.map(v=>v.vx)),2.5,.25);
      near(medianSorted(oblique.vectors.map(v=>v.vy)),-1.5,.25);

      const sample={...observed,coverage:1,pose_gate:{ok:true},motion:{rms:0},flow_regime:flowRegimeResult(observed,[],1)};
      const r=buildAuditReceipt([sample,sample,sample],{source:'合成检验',water_depth_m:1});
      if(r.verdict!=='PASS_METRIC'||r.flow_regime.cells.length!==sample.vectors.length)throw Error('audit did not aggregate the complete physical field');
      near(r.flow_regime.froude_number,Math.sqrt(11.25/9.81),.02);
      const withheld=buildAuditReceipt([{...sample,coverage:.1}],{water_depth_m:1});
      if(withheld.summary.speed_m_s!==null||withheld.flow_regime.froude_number!==null||withheld.flow_regime.hydraulic_regime!==null)throw Error('withheld receipt leaked Fr');
      openReceiptModal(r,testPng);
      if(!/^[0-9a-f]{64}$/.test(r.sha256)||!$('receiptRegimeLabel').textContent.includes('Fr '))throw Error('flow regime receipt UI/signing');
      return {receipt:JSON.stringify(r),png:lastReceipt.pngUrl};
    })()
  `,sandbox);
  const bytes=Buffer.from(signed.png.split(',')[1],'base64');
  let found=false;
  for(let offset=8;offset<bytes.length;){
    const length=bytes.readUInt32BE(offset),type=bytes.toString('ascii',offset+4,offset+8);
    if(type==='iTXt'){
      const data=bytes.subarray(offset+8,offset+8+length);
      const separator=data.indexOf(0);
      assert.equal(data.toString('ascii',0,separator),'FLOW-VIS audit receipt');
      assert.equal(data.toString('utf8',separator+5),signed.receipt);
      const payload=JSON.parse(signed.receipt),hash=payload.sha256;
      delete payload.sha256;
      assert.equal(require('node:crypto').createHash('sha256').update(JSON.stringify(payload)).digest('hex'),hash);
      assert.ok(payload.flow_regime.cells.length);
      found=true;
    }
    offset+=length+12;
  }
  assert.ok(found,'PNG carried no signed iTXt receipt');
  console.log('orthographic ensemble and VFR gates, NMT, analytic flow regimes, Fr and signed PNG receipt: passed');
  const ticket = vm.runInContext(`
    (()=>{
      const uploads=[],shares=[];
      window.AndroidBridge={
        getDeviceInfoJson:()=>JSON.stringify({device_model:'测试机',os_version:'14',abi:'arm64-v8a'}),
        saveEvidenceFile:(filename,mimeType,data)=>{
          uploads.push({filename,mimeType,data});
          return JSON.stringify({ok:true,filename,relativePath:'Download/FlowVis',uri:'content://test/'+filename});
        },
        shareEvidenceFile:(uri,mimeType)=>shares.push({uri,mimeType}),
      };
      window.innerWidth=844;window.innerHeight=390;
      const vectors=[0,.03,.031].map((speed,x)=>({x,y:5,speed,pixel_speed:speed}));
      const sample={calibrated:true,coverage:.75,eligible:4,pose_gate:{ok:true},vectors,
        rejected:[{x:3,y:5,reason:'weak_texture'}],analysis_resolution:{low_w:480,low_h:270,high_w:960,high_h:540}};
      const cal=calibrateHomography({water_plane_confirmed:true,control_points:rectGcpControls(
        [{x:10,y:10},{x:110,y:10},{x:110,y:110},{x:10,y:110}],10,10)},120,120);
      if(!cal.ok)throw Error('scale fixture invalid');
      const scale_checks=['near','mid','far'].map((position,i)=>measureScaleCheck(cal,position,[[20,20+i*25],[40,20+i*25]],2.5));
      if(scale_checks.some(c=>!c||Math.abs(c.measured_m-2)>1e-9||Math.abs(c.error_m+.5)>1e-9||Math.abs(c.signed_error_pct+20)>1e-9))
        throw Error('independent scale errors');
      const meta={id:'ticket011',source:'静水测试',scale_checks,calibration_elapsed_ms:910,
        click_to_first_sample_ms:2075,click_to_receipt_ms:6080,capture_window_ms:4000,capture_countdown_ms:2000};
      for(const name of ['baseline',ROBUST_FLOW_PROFILE,PTV_FLOW_PROFILE,HYBRID_FLOW_PROFILE,ORTHO_FLOW_PROFILE]){
        $('flowProfileSelect').value=name;
        $('flowProfileSelect').onchange();
        if(buildAuditReceipt([],meta).flow_profile!==name)throw Error('flow profile switch');
      }
      const near=buildAuditReceipt([{...sample,processing_ms:11},{...sample,processing_ms:31}],meta);
      if(near.measurement_state!=='MEASURED_NEAR_ZERO'||near.verdict!=='PASS_METRIC'||
         near.summary.valid_near_zero_cells!==2||near.summary.valid_nonzero_cells!==1||near.summary.withheld_or_rejected_cells!==1)
        throw Error('near zero did not stay separate from rejection');
      const rejected=buildAuditReceipt([{...sample,vectors:[],coverage:0}],meta);
      if(rejected.measurement_state!=='UNABLE_TO_MEASURE_WITHHELD'||rejected.verdict!=='WITHHELD_REJECTED'||
        rejected.summary.valid_near_zero_cells!==0||rejected.summary.withheld_or_rejected_cells!==4)throw Error('rejection counted as zero');
      openReceiptModal(near,testPng);
      $('exportReceiptJson').onclick();$('exportReceiptPng').onclick();$('shareReceiptFile').onclick();
      return {json:JSON.stringify(near),uploads,shares};
    })()
  `,sandbox);
  const payload=JSON.parse(ticket.json);
  assert.equal(payload.device_telemetry.device_model,'测试机');
  assert.equal(payload.device_telemetry.analysis_resolution.high_w,960);
  assert.equal(payload.device_telemetry.viewport.w,844);
  assert.deepEqual(payload.timing_summary,{
    flow_profile:'ortho_ensemble_nmt_v1',calibration_elapsed_ms:910,click_to_first_sample_ms:2075,
    click_to_receipt_ms:6080,capture_countdown_ms:2000,capture_window_ms:4000,
    batch_processing_ms_median:21,batch_processing_ms_p95:31,effective_sample_count:2,effective_sample_hz:.5,
  });
  assert.equal(payload.scale_checks.length,3);
  assert.equal(ticket.uploads[0].filename,'audit-receipt-ticket011.json');
  assert.equal(ticket.uploads[0].mimeType,'application/json');
  assert.deepEqual(JSON.parse(Buffer.from(ticket.uploads[0].data,'base64').toString('utf8')),payload);
  assert.equal(ticket.uploads[1].filename,'flow-evidence-ticket011.png');
  assert.equal(ticket.uploads[1].mimeType,'image/png');
  assert.ok(Buffer.from(ticket.uploads[1].data,'base64').includes('FLOW-VIS audit receipt'));
  assert.equal(ticket.shares[0].uri,'content://test/flow-evidence-ticket011.png');
  assert.equal(ticket.shares[0].mimeType,'image/png');
  console.log('ticket 011 timing and device telemetry, near-zero/rejection, three scale checks, profiles and Android exports: passed');
  let timerId=0;
  const timers=[];
  sandbox.setTimeout=(fn,delay)=>{timers.push({fn,delay});return ++timerId;};
  sandbox.setInterval=()=>++timerId;
  sandbox.clearTimeout=sandbox.clearInterval=()=>{};
  const usb=await vm.runInContext(`
    (async()=>{
      $('usbAccessoryPill').dataset={};
      $('hudCard').dataset={};
      const range={distance_mm:3420,mapped_host_ns:'5410000000123456'};
      const imu={pitch_deg:36.9,steady:true,mapped_host_ns:'5410000001123456'};
      const event={source:'remote_3_5mm',seq:45,pitch_deg:36.9,mcu_tick_us:'60000',
        received_host_ns:'5410000002234567',mapped_host_ns:'5410000002123456',steady:true,range};
      const stable={state:'synced',protocol:'frame-v1',boot_id:5,connection_epoch:'test-session',imu,range};
      let hardware={...stable,shutters:[event]},cadence;
      window.AndroidBridge.readUsbAccessoryJson=interval=>{cadence=interval;return JSON.stringify(hardware);};
      stream={};
      activeRun={};
      waterAnchor={transform:identityMotion};
      for(let i=1;i<=5;i++)observeUsbCameraCadence({mediaTime:i/30,presentedFrames:i});
      pollUsbAccessory();
      near(cadence,1000/30,1e-6);
      if(captureState.phase!=='sampling'||captureState.usbTrigger?.source!=='remote_3_5mm')throw Error('hardware shutter did not start immediately');
      if(!$('usbAccessoryPill').textContent.includes('已同步')||!$('usbAccessoryPill').textContent.includes('3.42 m'))throw Error('USB HUD telemetry');
      const vectors=[1,2,3].map((speed,x)=>({x,y:5,speed,pixel_speed:speed}));
      const samples=[{calibrated:true,coverage:.75,eligible:4,pose_gate:{ok:true},vectors}];
      captureState.samples=samples;
      latest=samples[0];
      const shake={...imu,steady:false,received_age_ms:0};
      hardware={...stable,imu:shake,last_shake:shake};
      pollUsbAccessory();
      if(!captureState.usbMotion||$('hudCard').dataset.state!=='warn'||latest)throw Error('USB motion did not withdraw output');
      hardware={state:'not_connected'};
      await finalizeSteadyCapture();
      const receipt=lastReceipt.receipt;
      if(receipt.verdict!=='WITHHELD_REJECTED'||receipt.summary.speed_m_s!==null||receipt.summary.pixel_speed_px_s!==null)
        throw Error('disconnect retroactively cleared motion veto');
      if(receipt.usb_accessory.trigger.mapped_host_ns!==event.mapped_host_ns||
        receipt.usb_accessory.trigger.range.distance_mm!==3420||receipt.usb_accessory.end.state!=='not_connected')
        throw Error('trigger evidence was lost');
      startSteadyCapture();
      if(captureState.phase!=='countdown')throw Error('screen shutter lost its countdown');
      cancelSteadyCapture();
      const visual=buildAuditReceipt([...samples,{...samples[0],t:.1}]);
      if(visual.verdict!=='PASS_METRIC'||'usb_accessory' in visual)throw Error('visual fallback lost');
      stream=undefined;
      hardware={...stable,imu:shake,shutters:[event]};
      pollUsbAccessory();
      if(cadence!==0||captureState.phase!=='idle'||usbMotionActive())throw Error('live accessory used for a file');
      return JSON.stringify(receipt);
    })()
  `,sandbox);
  const usbReceipt=JSON.parse(usb),usbHash=usbReceipt.sha256;
  delete usbReceipt.sha256;
  assert.equal(require('node:crypto').createHash('sha256').update(JSON.stringify(usbReceipt)).digest('hex'),usbHash);
  usbReceipt.usb_accessory.trigger.pitch_deg=12;
  assert.notEqual(require('node:crypto').createHash('sha256').update(JSON.stringify(usbReceipt)).digest('hex'),usbHash);
  assert.ok(timers.some(({delay})=>delay===4000));
  assert.ok(timers.some(({delay})=>delay===2000));
  console.log('ticket 017 mocked USB HUD, four-second shutter, motion withdrawal, visual fallback and hashed metadata: passed');
}).catch(error=>{console.error(error);process.exitCode=1;});
