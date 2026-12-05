'use strict';
const $ = id => document.getElementById(id);
const video = $('video'), canvas = $('overlay'), overlay = canvas.getContext('2d');
const work = document.createElement('canvas'), ctx = work.getContext('2d', {willReadFrequently:true});
const params = new URLSearchParams(location.search);
const urlProfile=params.get('flowProfile');
let requestedFlowProfile=isOrthoProfile(urlProfile)||urlProfile===ROBUST_FLOW_PROFILE?urlProfile:null;
$('orthoEnsembleMode').checked=isOrthoProfile(requestedFlowProfile);
const activeFlowProfile=()=>requestedFlowProfile;
$('flowProfileSelect').value=activeFlowProfile()||'baseline';
const waterDepth = () => {const value=Number($('waterDepthInput').value);return Number.isFinite(value)&&value>0?value:null;};
$('lab').href = '/lab?' + params.toString();
let stream, url, generation = 0, previous, latest, ref, calibration, callback, picking = false;
let waterPolygon = [], draft = [], drawing = false, selected = null, resumeAfterDrawing = false;
let waterMask=null, proposedMask=null, assisted=false;
let assistPixels=null, assistPrompts=[], assistPositive=true;
let waterAnchor=null,waterStatus='请确认水域，尽量保留岸上纹理';
let savedSelection=null,loopEpoch=0,activeRun=null,visibleRun=null,starting=false,lastMediaTime=null,trackingFailures=0;
let bankPicking=false,bankDraft=[],pendingSelection=null;
let gcpPicking=false,gcpDraft=[],pendingGcpSpec=null,lastPoseGate=null;
let scalePick=null;
const scaleLabels={near:'近',mid:'中',far:'远'};
let activeDrawer=null,minimalHud=false;
let lastReceipt=null,advisoryDismissed={glare:false,bedlock:false},advisoryKind=null,loadedGcpTemplate=null;
let captureState={phase:'idle',timer:null,ticker:null,startedAt:0,samples:[]},suppressNextClick=false,pointerActive=false;
const CAPTURE_COUNTDOWN_MS=2000,CAPTURE_DURATION_MS=4000;
const EXTERNAL_MOTION_REASON='外设检测到机位晃动，已撤下读数';
let usbAccessory=null,cameraCadence=null;
const loupe=$('loupe'),loupeCtx=loupe?.getContext?.('2d');
let sessionHistory=[];
let flowWorker=null,workerReady=false,workerBusy=false,workerEnding=false,frameBuffer=[],lastCaptured=null,lastSubmitted=null,droppedFrames=0,preferVideoFrame=true;
let compatibleOrthoFrames=[],compatibleRegimeFrames=[];
const captureCanvas=document.createElement('canvas'),captureCtx=captureCanvas.getContext('2d',{willReadFrequently:true});
const token=params.get('token')||'';
async function datasetRequest(path,body){
  const options={headers:{'X-Flow-Token':token}};
  if(body!==undefined){
    options.method='POST';options.headers['Content-Type']='application/json';
    options.body=JSON.stringify(body);
    options.keepalive=options.body.length<60000;
  }
  const response=await fetch(path,options);
  if(!response.ok)throw Error('保存接口 HTTP '+response.status);
  return response;
}
function updateRecorder(){
  const run=visibleRun;
  if(window.AndroidBridge||run?.offline){
    $('record').disabled=$('downloadJson').disabled=true;
    $('recordDot').classList.remove('active','error');
    $('recordState').textContent='离线测量';
    $('recordDetail').textContent='稳态采集后可在凭证中导出 JSON 和 PNG';
    $('recordBadge').textContent='本地凭证';
    return;
  }
  const ready=!!$('datasetHistory').value||!!run?.created;
  $('record').disabled=$('downloadJson').disabled=!ready;
  $('recordDot').classList.toggle('active',!!run&&!run.closed&&!run.error);
  $('recordDot').classList.toggle('error',!!run?.error);
  if(!run){$('recordState').textContent='等待开始分析';$('recordDetail').textContent='分析开始后自动记录逐帧数据';$('recordBadge').textContent='开始分析后自动记录数据集';return;}
  $('recordState').textContent=run.error?'保存暂时失败，正在重试':run.closed?'本次分析已结束': '正在自动记录';
  $('recordDetail').textContent='已保存 '+run.saved+' / '+run.next+' 条 · '+run.frames+' 组测点 · '+run.id.slice(0,8);
  $('recordBadge').textContent=(run.error?'保存异常，正在重试':run.closed?'本次分析结束':'自动记录中')+' · '+run.saved+'/'+run.next+' 条'+(run.saved<run.next?'（待保存）':'');
}
async function refreshHistory(selectId){
  if(window.AndroidBridge)return;
  try{
    const response=await datasetRequest('/api/live-sessions');
    sessionHistory=(await response.json()).sessions;
    const select=$('datasetHistory'),choice=selectId||select.value||visibleRun?.id;
    select.replaceChildren();
    const placeholder=document.createElement('option');placeholder.value='';placeholder.textContent='本次分析数据';select.append(placeholder);
    for(const item of sessionHistory){
      const option=document.createElement('option');option.value=item.id;
      option.textContent=item.source+' · '+item.started_at.slice(0,19).replace('T',' ')+' · '+item.saved+' 条';
      select.append(option);
    }
    if(sessionHistory.some(item=>item.id===choice))select.value=choice;
    updateRecorder();
  }catch(_){/* Live uploads report their own failures. */}
}
async function flushRun(run){
  if(window.AndroidBridge||run.offline){run.pending.length=0;return;}
  if(run.uploading||run.retry)return;
  run.uploading=true;
  try{
    if(!run.created){
      await datasetRequest('/api/live-sessions',{id:run.id,metadata:run.metadata});
      run.created=true;
      refreshHistory(run===visibleRun?run.id:undefined);
    }
    while(run.pending.length){
      const batch=run.batch||(run.batch=run.pending.slice(0,4));
      const response=await datasetRequest('/api/live-sessions/'+run.id+'/samples',{samples:batch});
      const result=await response.json();
      run.saved=result.saved;run.pending.splice(0,batch.length);run.batch=null;
    }
    run.error=null;
    if(run.closed)refreshHistory();
  }catch(error){
    if(error instanceof TypeError){
      run.offline=true;run.pending.length=0;run.batch=null;run.error=null;
      return;
    }
    run.error=error.message;
    if(!run.retry)run.retry=setTimeout(()=>{run.retry=null;flushRun(run);},1500);
  }finally{run.uploading=false;updateRecorder();}
}
function beginRun(selection){
  finishRun('重新启动分析');
  const id=Array.from(crypto.getRandomValues(new Uint8Array(16)),v=>v.toString(16).padStart(2,'0')).join('');
  const region=selection.region,background=typeof Worker==='function'&&typeof OffscreenCanvas==='function';
  const metadata={schema_version:1,algorithm_version:'0.9',source:$('source').textContent,
    source_kind:stream?'camera':'video',source_width:video.videoWidth,source_height:video.videoHeight,
    duration_s:Number.isFinite(video.duration)?video.duration:null,anchor_time_s:selection.t,
    analysis_width:work.width,analysis_height:work.height,started_at:new Date().toISOString(),
    mask_source:selection.source,initial_polygon:region.polygon,segmentation_prompts:selection.segmentationPrompts||[],
    initial_mask:region.mask?Array.from(region.mask):null,static_features:selection.features,reference_source:selection.referenceSource||'automatic',
    calibration_mode:calibration?.mode||(calibration?'pinhole':null),pose_mode:calibration?.poseMode||null,control_points:calibration?.controls||null,
    sample_interval_s:background?null:.12,sampling_mode:background?'adaptive_multi_pair':'legacy_single_pair',capture_interval_target_s:background ? .03 : null,measurement_width:background?captureCanvas.width:work.width,measurement_height:background?captureCanvas.height:work.height,direction_conventions:{image:'0° right, 90° up',metric:'0° positive plane x, 90° positive plane y'},
    ...((background||isOrthoProfile(activeFlowProfile()))&&activeFlowProfile()?{measurement_profile:activeFlowProfile()}:{}),
    ...(waterDepth()!==null?{water_depth_m:waterDepth()}:{}),
  };
  activeRun=visibleRun={id,metadata,pending:[],next:0,saved:0,frames:0,created:false,closed:false,uploading:false,error:null,retry:null};
  $('datasetHistory').value='';
  updateRecorder();flushRun(activeRun);
}
function recordSample(sample){
  const run=activeRun;if(!run)return;
  if(window.AndroidBridge||run.offline)return;
  run.pending.push({seq:run.next++,recorded_at:new Date().toISOString(),vectors:[],...sample});
  if(sample.status==='analyzed')run.frames++;
  updateRecorder();
  if(run.pending.length>=4){if(run.flushTimer){clearTimeout(run.flushTimer);run.flushTimer=null;}flushRun(run);}
  else if(!run.flushTimer)run.flushTimer=setTimeout(()=>{run.flushTimer=null;flushRun(run);},250);
}
function finishRun(reason,extra={}){
  if(!activeRun)return;
  const run=activeRun;
  recordSample({status:'finished',reason,t:lastMediaTime??(Number.isFinite(video.currentTime)?video.currentTime:null),...extra});
  run.closed=true;activeRun=null;updateRecorder();flushRun(run);
  if(run.flushTimer){clearTimeout(run.flushTimer);run.flushTimer=null;}
}
async function downloadDataset(kind){
  const key=$('datasetHistory').value||visibleRun?.id;if(!key)return;
  try{
    const response=await datasetRequest('/api/live-sessions/'+key+'/'+kind);
    const object=URL.createObjectURL(await response.blob());
    const a=document.createElement('a');a.href=object;a.download='flow-'+key+'.'+(kind==='vectors.csv'?'csv':'json');a.click();
    setTimeout(()=>URL.revokeObjectURL(object),1000);
  }catch(error){$('recordDetail').textContent='下载失败：'+error.message;}
}
function clearResult(message) {
  previous = latest = undefined;
  overlay.clearRect(0,0,canvas.width,canvas.height);
  $('speed').textContent = '— m/s'; $('coverage').textContent = '—';
  $('speedLabel').textContent='测区表面流速中位数';
  $('mode').textContent = '等待有效尺度'; $('direction').textContent='—';$('directionLabel').textContent='等待有效流向';
  $('motionState').textContent = '等待定位'; $('motionDetail').textContent = '';
  if($('preprocessDetail'))$('preprocessDetail').textContent=$('shallowDebed')?.checked?'浅水去河床 (待启动)':'原始灰度基线';
  $('analysisStatus').textContent='等待有效测量';
  $('hint').textContent = message;
  $('scaleLegend').hidden = true;
  $('overlaySummary').hidden=true;
  updateRegimeHud(null,isOrthoProfile(activeFlowProfile())?'等待正射测量':null);
  $('regimeLegend').hidden=true;
  if($('hudCard')?.dataset)$('hudCard').dataset.state='idle';
  $('pointDetail').textContent = '点击有效测点查看局部速度及方向。';
  $('pointBar').hidden = true;
  updateCplMeter(null);
  updateStepPill();
}
function stop() {
  cancelSteadyCapture();
  finishRun('切换影像或关闭页面');
  stopFrameLoop();
  generation++;
  if (stream) stream.getTracks().forEach(t => t.stop());
  stream = undefined; video.pause(); video.srcObject = null; video.removeAttribute('src'); video.load();
  if(url) URL.revokeObjectURL(url); url = undefined;
  ref = calibration = undefined; picking = false; gcpPicking = false; gcpDraft = []; pendingGcpSpec = null; lastPoseGate = null; scalePick=null; canvas.classList.remove('picking');
  savedSelection=null;starting=false;lastMediaTime=null;$('restart').disabled=true;
  trackingFailures=0;lastReceipt=null;advisoryDismissed={glare:false,bedlock:false};
  if($('advisoryPill'))$('advisoryPill').hidden=true;
  if($('captureBtn'))$('captureBtn').disabled=true;
  hideLoupe();
  waterPolygon=[];waterMask=proposedMask=null;assistPixels=null;assistPrompts=[];waterAnchor=null;waterStatus='请确认水域，尽量保留岸上纹理';draft=[];drawing=false;selected=null;pendingSelection=null;bankDraft=[];setBankPicking(false);setDrawing(false);
  $('manualBank').disabled=true;
  canvas.classList.remove('inspect');$('water').disabled=$('autoWater').disabled=true;
  $('confirmed').checked = false; $('gcpConfirmed').checked = false; clearResult('等待取景');
}
function grayscale() {
  ctx.drawImage(video,0,0,work.width,work.height);
  const rgba = ctx.getImageData(0,0,work.width,work.height).data;
  const gray = new Uint8Array(work.width*work.height);
  for(let i=0;i<gray.length;i++) gray[i]=.299*rgba[4*i]+.587*rgba[4*i+1]+.114*rgba[4*i+2];
  return gray;
}
function forgetWater(message){
  cancelSteadyCapture();
  if(activeRun){
    recordSample({status:'rejected',reason:message,t:lastMediaTime});
    finishRun(message);stopFrameLoop();video.pause();
  }
  waterAnchor=null;waterPolygon=[];waterMask=null;ref=calibration=undefined;gcpPicking=false;gcpDraft=[];pendingGcpSpec=null;lastPoseGate=null;selected=null;scalePick=null;
  if($('captureBtn'))$('captureBtn').disabled=true;
  waterStatus=message;$('confirmed').checked=false;$('gcpConfirmed').checked=false;clearResult(message);
  syncSelectionControls();
  $('contextBar').hidden=false;
}
function paintPolygon(){
  const mask=drawing?(assisted?proposedMask:null):waterMask;
  if(mask){
    overlay.fillStyle=drawing?'#35cdaa32':'#35cdaa55';
    for(let y=0;y<canvas.height;y++){
      let x=0;
      while(x<canvas.width){
        while(x<canvas.width&&!mask[y*canvas.width+x])x++;
        const start=x;
        while(x<canvas.width&&mask[y*canvas.width+x])x++;
        if(x>start)overlay.fillRect(start,y,x-start,1);
      }
    }
    if(drawing&&assisted){
      overlay.strokeStyle='#6af1d0';overlay.lineWidth=.8;overlay.beginPath();
      for(let y=0;y<canvas.height;y++)for(let x=0;x<canvas.width;x++){
        const p=y*canvas.width+x;if(!mask[p])continue;
        if(x===0||!mask[p-1]){overlay.moveTo(x,y);overlay.lineTo(x,y+1);}
        if(x===canvas.width-1||!mask[p+1]){overlay.moveTo(x+1,y);overlay.lineTo(x+1,y+1);}
        if(y===0||!mask[p-canvas.width]){overlay.moveTo(x,y);overlay.lineTo(x+1,y);}
        if(y===canvas.height-1||!mask[p+canvas.width]){overlay.moveTo(x,y+1);overlay.lineTo(x+1,y+1);}
      }
      overlay.stroke();
      for(const p of assistPrompts){
        overlay.fillStyle=p.water?'#55f5ad':'#ff967a';overlay.strokeStyle='#092721';overlay.lineWidth=1.5;
        overlay.beginPath();overlay.arc(p.x,p.y,5,0,Math.PI*2);overlay.fill();overlay.stroke();
        overlay.fillStyle='#10221c';overlay.font='bold 9px sans-serif';overlay.fillText(p.water?'+':'−',p.x-3,p.y+3);
      }
    }
    return;
  }
  const points=drawing?draft:waterPolygon;
  if(!points.length)return;
  overlay.beginPath();points.forEach((p,i)=>i?overlay.lineTo(p.x,p.y):overlay.moveTo(p.x,p.y));
  if(points.length>=3){overlay.closePath();overlay.fillStyle='#35cdaa22';overlay.fill();}
  overlay.strokeStyle='#6af1d0';overlay.lineWidth=1.3;overlay.stroke();
  if(drawing)for(const p of points){overlay.fillStyle='#9affdf';overlay.beginPath();overlay.arc(p.x,p.y,3,0,Math.PI*2);overlay.fill();}
}
function paintBankPoints(){
  const points=bankPicking?bankDraft:waterAnchor?.referenceSource==='manual'?waterAnchor.features.map(p=>transformPoint(waterAnchor.transform,p.x,p.y)):[];
  points.forEach((p,i)=>{
    if(p.x<0||p.y<0||p.x>=canvas.width||p.y>=canvas.height)return;
    overlay.strokeStyle='#081319';overlay.lineWidth=3.8;overlay.beginPath();overlay.arc(p.x,p.y,5,0,Math.PI*2);overlay.stroke();
    overlay.strokeStyle='#ffda6b';overlay.lineWidth=1.8;overlay.stroke();
    overlay.fillStyle='#ffda6b';overlay.font='bold 10px sans-serif';overlay.lineWidth=3;overlay.strokeStyle='#081319';
    overlay.strokeText(String(i+1),p.x+7,p.y-5);overlay.fillText(String(i+1),p.x+7,p.y-5);
  });
}
function paintGcpQuad(){
  let pts=[];
  if(gcpPicking){
    pts=gcpDraft.map(p=>({x:p.x,y:p.y}));
  }else if(calibration?.mode==='gcp4'&&Array.isArray(calibration.controls)){
    const t=waterAnchor?composeMotion(waterAnchor.transform,inverseMotion(calibration.anchorTransform||identityMotion)):identityMotion;
    pts=calibration.controls.map(c=>transformPoint(t,c.image_px[0],c.image_px[1]));
  }
  if(!pts.length)return;
  overlay.save();
  if(pts.length>=2){
    overlay.beginPath();pts.forEach((p,i)=>i?overlay.lineTo(p.x,p.y):overlay.moveTo(p.x,p.y));
    if(pts.length===4)overlay.closePath();
    overlay.strokeStyle='#ffd166';overlay.lineWidth=1.8;overlay.setLineDash([5,4]);overlay.stroke();
    overlay.setLineDash([]);
  }
  pts.forEach((p,i)=>{
    overlay.fillStyle='#ffd166';overlay.strokeStyle='#081319';overlay.lineWidth=3;
    overlay.beginPath();overlay.arc(p.x,p.y,4,0,Math.PI*2);overlay.fill();overlay.stroke();
    overlay.font='bold 10px sans-serif';overlay.strokeText('G'+(i+1),p.x+6,p.y+11);overlay.fillText('G'+(i+1),p.x+6,p.y+11);
  });
  overlay.restore();
}
function bankInstruction(){
  return $('manualBank').checked?'先圈选完整水域，再点选两岸稳定标志物':'自动选择水域外的分散纹理';
}
function openDrawer(name){
  activeDrawer=activeDrawer===name?null:name;
  $('drawerTools').hidden=activeDrawer!=='tools';
  $('drawerData').hidden=activeDrawer!=='data';
  $('toggleTools').setAttribute('aria-expanded',String(activeDrawer==='tools'));
  $('toggleData').setAttribute('aria-expanded',String(activeDrawer==='data'));
}
function setMinimalHud(enabled){
  minimalHud=!!enabled;
  if(minimalHud)openDrawer(null);
  document.body?.classList?.toggle('minimal-hud',minimalHud);
  $('restoreHud').hidden=!minimalHud;
  $('toggleMinimal').setAttribute('aria-pressed',String(minimalHud));
  updateStepPill();
}
function syncSelectionControls(){
  for(const id of ['finish','undo','cancelMask'])$(id).hidden=!drawing;
  $('water').hidden=bankPicking||(drawing&&!assisted);
  $('autoWater').hidden=bankPicking||(drawing&&assisted);
  $('restart').hidden=drawing||bankPicking;
  $('undo').hidden=!drawing;
  $('assistControls').hidden=!(drawing&&assisted);
  for(const id of ['finishBank','undoBank','cancelBank'])$(id).hidden=!bankPicking;
  $('gcpActions').hidden=!gcpPicking;
  const activeContext=drawing||bankPicking||picking||gcpPicking||!!scalePick;
  $('cancelScaleCheck').hidden=!scalePick;
  $('contextBar').hidden=!activeContext;
  if(activeContext)openDrawer(null);
  if(!gcpPicking&&!bankPicking&&!(drawing&&!assisted))hideLoupe();
  $('manualBank').disabled=bankPicking||!video.videoWidth;
  canvas.classList.toggle('picking',activeContext);
  if($('captureBtn'))$('captureBtn').disabled=!waterAnchor||activeContext||captureState.phase!=='idle';
  updateStepPill();
}
function setDrawing(value){
  drawing=value;
  syncSelectionControls();
}
function setBankPicking(value){
  bankPicking=value;syncSelectionControls();
  $('bankInstruction').textContent=value?'已选 '+bankDraft.length+' 个 · 至少4个，建议6–8个，分散在两岸及上下':' '+bankInstruction();
  $('finishBank').disabled=value&&!distributed(bankDraft,work.width,work.height,4);
}
function analyze(a,b,dt,motion=identityMotion,priorRegion={polygon:waterPolygon,mask:waterMask},poseGate=false,priorTransform=identityMotion,currentTransform=identityMotion){
  const w=work.width,h=work.height,vectors=[];let eligible=0;
  const gcpMode=!!calibration&&(calibration.mode==='gcp4'||!!calibration.homography);
  const gate=typeof poseGate==='object'&&poseGate!==null?poseGate:{ok:!!poseGate,reason:poseGate?'OK':null};
  const stationary=(!gcpMode&&ref)?track(a,b,ref.x,ref.y,w,h):null;
  const anchored=(!gcpMode&&ref)?track(ref.gray,b,ref.x,ref.y,w,h):null;
  const stable=gcpMode?gate.ok:(gate.ok&&!!stationary&&!!anchored&&Math.hypot(stationary.dx,stationary.dy)===0&&Math.hypot(anchored.dx,anchored.dy)===0);
  const calibrated=!!calibration&&stable;
  const currentRegion={polygon:waterPolygon,mask:waterMask},inv=inverseMotion(motion);
  for(let y=16;y<h-15;y+=step)for(let x=16;x<w-15;x+=step){
    if(x<15||y<15||x>=w-15||y>=h-15)continue;
    if(!regionPatch(x,y,currentRegion,w,h))continue;
    if(ref&&!gcpMode&&Math.hypot(x-ref.x,y-ref.y)<35)continue;
    const p=transformPoint(inv,x,y),x0=Math.round(p.x),y0=Math.round(p.y);
    if(!regionPatch(x0,y0,priorRegion,w,h))continue;
    const predicted=transformPoint(motion,x0,y0);
    eligible++;const m=track(a,b,x0,y0,w,h,predicted.x,predicted.y);if(!m)continue;
    const endX=x0+m.dx+m.subX,endY=y0+m.dy+m.subY;
    if(!regionPatch(Math.round(endX),Math.round(endY),currentRegion,w,h))continue;
    const dx=endX-predicted.x,dy=endY-predicted.y;
    const vector={x,y,dx,dy,raw_dx:m.dx+m.subX,raw_dy:m.dy+m.subY,from_x:x0,from_y:y0,score:m.score,pixel_speed:Math.hypot(dx,dy)/dt,
      image_direction_deg:Math.hypot(dx,dy)>.15?directionDeg(dx,-dy):null};
    if(calibrated){
      const proj=projectMetricDisplacement(x0,y0,endX,endY,dt,w,h,calibration,priorTransform,currentTransform);
      if(proj.valid){
        vector.x_m=proj.x_m;vector.y_m=proj.y_m;vector.vx=proj.vx;vector.vy=proj.vy;vector.speed=proj.speed;
        vector.metric_direction_deg=Math.hypot(dx,dy)>.15?directionDeg(vector.vx,vector.vy):null;
        vector.metric_valid=true;
      }else{
        vector.metric_valid=false;vector.projection_reason=proj.reason;
      }
    }
    vectors.push(vector);
  }
  return {vectors,eligible,stable,calibrated,calibration_mode:gcpMode?'gcp4':(calibration?'pinhole':null),pose_mode:gcpMode?(calibration.poseMode||'compensated'):(calibration?'fixed':null),pose_gate_reason:gate.reason||null,dt};
}
function processSample(gray,t){
  const started=performance.now();
  const w=work.width,h=work.height;
  if(!waterAnchor){
    clearResult(waterStatus);return;
  }
  const estimate=estimateMotion(waterAnchor,gray,w,h);
  if(!estimate){
    trackingFailures++;
    if(activeRun&&trackingFailures<3){
      recordSample({status:'rejected',reason:'岸上定位暂时不足',t});
      clearResult('岸上定位暂时不足，正在尝试恢复');return;
    }
    forgetWater('岸上定位不足或视角变化过大，请重新圈选水域');return;
  }
  trackingFailures=0;
  const region=warpRegion(waterAnchor.region,estimate.transform,w,h);
  const count=regionMask(region,w,h).reduce((n,v)=>n+v,0);
  if(count<waterAnchor.area*.6){forgetWater('原水域已大幅离开画面，请重新圈选');return;}
  waterPolygon=region.polygon;waterMask=region.mask;waterAnchor.transform=estimate.transform;
  const prior=previous;
  const frame={gray,high:gray,t,transform:estimate.transform,region};
  const dt=prior?t-prior.t:0;
  if(isOrthoProfile(activeFlowProfile())){
    processCompatibleOrtho(frame,estimate,w,h,prior);
    previous=frame;
    return;
  }
  if(!prior||dt<.12||dt>.6){
    clearResult('定位成功，正在获取下一分析帧');paintPolygon();paintBankPoints();paintGcpQuad();previous=frame;
    recordSample({status:'initializing',reason:prior?'帧间隔需重新采样':'定位成功，等待配对帧',t,motion:estimate});return;
  }
  const motion=composeMotion(estimate.transform,inverseMotion(prior.transform));
  const moved=maxMotion(motion,w,h);
  const gcpMode=!!calibration&&(calibration.mode==='gcp4'||!!calibration.homography);
  let poseGate;
  if(gcpMode){
    poseGate=evaluateMetricPose(estimate,[prior.transform],w,h,calibration,null,false);
    if(poseGate.invalidate){calibration=undefined;$('gcpConfirmed').checked=false;}
  }else{
    const poseStable=!!ref&&moved<=.5&&maxMotion(composeMotion(estimate.transform,inverseMotion(ref.transform)),w,h)<=.5;
    if(ref&&!poseStable){ref=calibration=undefined;$('confirmed').checked=false;}
    poseGate={ok:poseStable,reason:poseStable?'OK':(ref?'CAMERA_MOVED':'CAL_UNVERIFIED'),invalidate:!!ref&&!poseStable};
  }
  let result;
  if(activeFlowProfile()===ROBUST_FLOW_PROFILE){
    if(poseGate.ok&&!gcpMode){
      const matches=[prior.gray,ref.gray].map(before=>track(before,gray,ref.x,ref.y,w,h));
      if(matches.some(m=>!m||m.dx!==0||m.dy!==0))poseGate={ok:false,reason:'CAMERA_MOVED',invalidate:true};
    }
    result=adaptiveFlow(frame,[prior],w,h,w,h,ref,calibration,poseGate.ok,poseGate.reason,ROBUST_FLOW_PROFILE);
  }else{
    result=analyze(prior.gray,gray,dt,motion,prior.region,poseGate,prior.transform,estimate.transform);
  }
  lastPoseGate=poseGate;
  if(!gcpMode&&ref&&!result.stable){ref=calibration=undefined;$('confirmed').checked=false;}
  result.pose_gate=poseGate;
  result.glare=typeof computeGlareMetrics==='function'?computeGlareMetrics(gray,region,w,h,250):{glare_ratio:0,glare_pixels:0,water_pixels:0,threshold:250};
  result.bedlock_ratio=typeof computeBedlockRatio==='function'?computeBedlockRatio(result.vectors,result.calibrated):0;
  result.preprocess_mode=$('shallowDebed')?.checked?'temporal_median':'raw';
  result.preprocess_status=$('shallowDebed')?.checked?'active':'off';
  result.motion={...estimate,relative:motion,pair_displacement_px:moved,mode:moved>.5?'compensated':'stationary'};
  result.processing_ms=performance.now()-started;
  render(result,t);previous=frame;
}
function processCompatibleOrtho(frame,estimate,w,h,prior){
  const started=performance.now();
  const poseGate=evaluateMetricPose(estimate,[],w,h,calibration,null,false);
  lastPoseGate=poseGate;
  if(poseGate.invalidate){calibration=undefined;$('gcpConfirmed').checked=false;}
  if(!poseGate.ok){compatibleOrthoFrames=[];compatibleRegimeFrames=[];}
  const profile=activeFlowProfile(),historyLimit=orthoHistoryLimit(profile);
  const window=orthoFrameWindow(frame,compatibleOrthoFrames,historyLimit);
  if(prior&&window.cutAt>prior.t)compatibleRegimeFrames=[];
  const debed=$('shallowDebed').checked&&window.frames.length>=5;
  let use=window.frames;
  if(debed){
    const background=buildTemporalMedianBackground(use,w,h,waterAnchor.region);
    use=use.map(f=>({...f,ptvOriginal:f,gray:applyTemporalDebed(f.gray,background,f.transform,w,h,f.region)}));
  }
  const result=adaptiveFlow(use.at(-1),use.slice(0,-1),w,h,w,h,ref,calibration,poseGate.ok,poseGate.reason,profile);
  if(!result.vectors.length&&result.ortho_gate_reason==='ENSEMBLE_WARMUP'&&window.reason)result.ortho_gate_reason=window.reason;
  const relative=composeMotion(frame.transform,inverseMotion(prior?.transform||frame.transform)),moved=maxMotion(relative,w,h);
  result.pose_gate=poseGate;result.motion={...estimate,relative,pair_displacement_px:moved,mode:moved>.5?'compensated':'stationary'};
  result.glare=computeGlareMetrics(frame.gray,frame.region,w,h,250);
  result.bedlock_ratio=computeBedlockRatio(result.vectors,result.calibrated);
  result.preprocess_mode=$('shallowDebed').checked?'temporal_median':'raw';
  result.preprocess_status=debed?'active':result.preprocess_mode==='raw'?'off':'warming_up';
  result.preprocess_frames=window.frames.length;
  result.flow_regime=flowRegimeResult(result,compatibleRegimeFrames,waterDepth());
  result.processing_ms=performance.now()-started;
  compatibleOrthoFrames=window.frames.slice(1-historyLimit);
  result.flow_profile=profile;
  if(result.vectors.length>=Math.max(3,result.eligible*.4))compatibleRegimeFrames=[...compatibleRegimeFrames,result.vectors].slice(-4);
  render(result,frame.t);
}
function directionDeg(x,y){return (Math.atan2(y,x)*180/Math.PI+360)%360;}
function dominantDirection(vectors,metric){
  const valid=vectors.filter(v=>Number.isFinite(metric?v.metric_direction_deg:v.image_direction_deg));
  if(valid.length<3)return null;
  let x=0,y=0,total=0;
  for(const v of valid){
    const u=metric?v.vx:v.dx,w=metric?v.vy:-v.dy;
    x+=u;y+=w;total+=Math.hypot(u,w);
  }
  return total&&Math.hypot(x,y)/total>=.3?directionDeg(x,y):null;
}
function compassAngle(angle){
  const symbols=['→','↗','↑','↖','←','↙','↓','↘'];
  return symbols[Math.round(angle/45)%8]+' '+angle.toFixed(0)+'°';
}
const hydraulicLabels={subcritical:'缓流',critical:'临界流',supercritical:'急流'};
const regimeLabels={mainstream:'主流',recirculation:'回流',vortex:'漩涡',stagnant:'死水'};
const regimeColors={mainstream:'#49d7ad',recirculation:'#ffad6c',vortex:'#bf9cff',stagnant:'#99b6d0'};
function hydraulicLabel(regime){
  return Number.isFinite(regime?.froude_number)?hydraulicLabels[regime.hydraulic_regime]+' · Fr '+regime.froude_number.toFixed(2):null;
}
function regimeFractionsLabel(regime){
  return Object.entries(regimeLabels).map(([kind,label])=>label+' '+Math.round(regime.fractions[kind]*100)+'%').join(' · ');
}
function regimeIndicesLabel(regime){
  const ti=Number.isFinite(regime.turbulence_intensity)?(100*regime.turbulence_intensity).toFixed(1)+'%':'—';
  const direction=Number.isFinite(regime.direction_consistency)?regime.direction_consistency.toFixed(2):'—';
  return 'TI '+ti+' · Rdir '+direction;
}
function updateRegimeHud(regime,waiting){
  const badge=$('regimeBadge'),usable=!!regime?.dominant_regime;
  const hydraulic=hydraulicLabel(regime);
  badge.hidden=!usable&&!waiting;
  badge.textContent=usable?(hydraulic||regime.label):(waiting||'');
  if(badge.dataset)badge.dataset.state=usable?'active':'waiting';
  $('regimeDetails').hidden=!usable;
  if(!usable)return;
  $('regimeFractions').textContent=regimeFractionsLabel(regime);
  $('regimeIndices').textContent=regimeIndicesLabel(regime);
  $('regimeHydraulicRow').hidden=!hydraulic;
  $('regimeHydraulic').textContent=hydraulic?hydraulic+' · 水深 '+regime.water_depth_m+' m':'';
}
function paintRegimeOverlay(result,regime){
  const cells=new Map(regime.cells.map(cell=>[cell.row+','+cell.column,cell]));
  for(const v of result.vectors){
    const cell=cells.get(v.row+','+v.column);
    if(!cell)continue;
    overlay.fillStyle=regimeColors[cell.regime];overlay.globalAlpha=.32;
    if(v.screen_cell?.length===4){
      overlay.beginPath();overlay.moveTo(v.screen_cell[0].x,v.screen_cell[0].y);
      for(const point of v.screen_cell.slice(1))overlay.lineTo(point.x,point.y);
      overlay.closePath();overlay.fill();
    }else overlay.fillRect(v.x-step/2,v.y-step/2,step,step);
    overlay.globalAlpha=1;
  }
}
function paintVortexSymbols(result,regime){
  overlay.font='bold 15px sans-serif';overlay.lineWidth=3;overlay.strokeStyle='#161024';overlay.fillStyle='#eadbff';
  const vectors=new Map(result.vectors.map(v=>[v.row+','+v.column,v]));
  for(const cell of regime.cells){
    if(cell.regime!=='vortex'||!Number.isFinite(cell.x)||!Number.isFinite(cell.y))continue;
    const corners=vectors.get(cell.row+','+cell.column)?.screen_cell;
    const [a,b,,d]=corners?.length===4?corners:[];
    const orientation=a?Math.sign((b.x-a.x)*(d.y-a.y)-(b.y-a.y)*(d.x-a.x)):-1;
    const symbol=cell.rotation*orientation<0?'↺':'↻';
    overlay.strokeText(symbol,cell.x-6,cell.y+6);overlay.fillText(symbol,cell.x-6,cell.y+6);
  }
}
function render(result,t,save=true){
  if(usbMotionActive()){
    showUsbMotionWarning();
    return;
  }
  const w=canvas.width,h=canvas.height,outdoor=!!$('outdoorMode')?.checked;overlay.clearRect(0,0,w,h);
  paintPolygon();paintBankPoints();paintGcpQuad();paintGlareZebra();
  const coverage=result.eligible?result.vectors.length/result.eligible:0;
  const speeds=result.vectors.map(v=>v.speed).filter(Number.isFinite).sort((a,b)=>a-b);
  const trusted=result.calibrated&&speeds.length>=Math.max(3,result.eligible*.4);
  const middle=Math.floor(speeds.length/2);
  const medianSpeed=trusted?(speeds[middle]+speeds[Math.ceil(speeds.length/2)-1])/2:null;
  const lockWithheld=medianSpeed>NEAR_ZERO_THRESHOLD_M_S&&(result.bedlock_ratio||0)>=.70&&ptvDirectionalConsistency(result.vectors)<.50;
  const speed=lockWithheld?null:medianSpeed;
  const metric=result.calibrated;
  const values=result.vectors.map(v=>metric?v.speed:v.pixel_speed).filter(Number.isFinite);
  const maximum=Math.max(.01,...values);
  const unit=metric?'m/s':'px/s';
  const ortho=isOrthoProfile(result.measurement_profile)||!!result.ortho_grid;
  const depth=waterDepth();
  const computedRegime=result.flow_regime||(ortho||depth!==null?flowRegimeResult(result,[],depth,speed):null);
  const regime=computedRegime?{...computedRegime,...FlowRegime.hydraulic(depth,speed)}:null;
  const hasZones=!!$('regimeOverlay').checked&&ortho&&!!regime?.dominant_regime;
  const waiting=ortho?(result.ortho_gate_reason==='CAL_UNVERIFIED'?'需四点标定':
    result.ortho_gate_reason?.startsWith('TIME_')?'重新同步帧':
    !result.calibrated?'正射尺度撤数':'等待正射测量'):$('regimeOverlay').checked?'分区需正射':null;
  updateRegimeHud(regime,waiting);
  $('regimeLegend').hidden=!hasZones;
  if(hasZones)paintRegimeOverlay(result,regime);
  $('scaleLegend').hidden=!values.length||hasZones;
  $('scaleRange').textContent='0 – '+maximum.toFixed(metric?2:1)+' '+unit;
  if($('showRejected').checked&&result.rejected){
    overlay.strokeStyle=outdoor?'rgba(255,214,130,.85)':'#b3c1c3b0';overlay.lineWidth=outdoor?1.3:1;
    for(const p of result.rejected){overlay.beginPath();overlay.moveTo(p.x-2,p.y-2);overlay.lineTo(p.x+2,p.y+2);overlay.moveTo(p.x+2,p.y-2);overlay.lineTo(p.x-2,p.y+2);overlay.stroke();}
  }
  for(const v of result.vectors){
    const value=metric?v.speed:v.pixel_speed;
    if(!Number.isFinite(value))continue;
    const color='hsl('+Math.round(205-190*Math.min(1,value/maximum))+' '+(outdoor?'100% 68%':'95% 65%')+')';
    const magnitude=Math.hypot(v.dx,v.dy),length=Math.min(step*1.25,Math.max(11,magnitude*4));
    const dx=magnitude?length*v.dx/magnitude:0,dy=magnitude?length*v.dy/magnitude:0,angle=Math.atan2(dy,dx),x=v.x+dx,y=v.y+dy;
    if($('heatmap').checked&&!hasZones){
      overlay.globalAlpha=outdoor?.36:.28;overlay.fillStyle=color;overlay.fillRect(v.x-step/2,v.y-step/2,step,step);overlay.globalAlpha=1;
    }
    overlay.strokeStyle=color;overlay.fillStyle=color;overlay.lineWidth=outdoor?2.2:1.8;
    overlay.beginPath();overlay.arc(v.x,v.y,outdoor?3:2.5,0,Math.PI*2);overlay.fill();
    if(magnitude>.15){
      overlay.beginPath();overlay.moveTo(v.x,v.y);overlay.lineTo(x,y);overlay.lineTo(x-5*Math.cos(angle-.5),y-5*Math.sin(angle-.5));overlay.moveTo(x,y);overlay.lineTo(x-5*Math.cos(angle+.5),y-5*Math.sin(angle+.5));
      overlay.strokeStyle='#050b10';overlay.lineWidth=outdoor?4.6:3.6;overlay.stroke();overlay.strokeStyle=color;overlay.lineWidth=outdoor?2.3:1.8;overlay.stroke();
    }
    if($('showValues').checked){overlay.font=(outdoor?'bold 10px':'bold 9px')+' sans-serif';overlay.lineWidth=outdoor?3.6:3;overlay.strokeStyle='#050a0d';overlay.fillStyle='#fff';const label=value.toFixed(metric?2:1);overlay.strokeText(label,v.x+3,v.y-6);overlay.fillText(label,v.x+3,v.y-6);}
  }
  if(hasZones)paintVortexSymbols(result,regime);
  if(ref&&(!calibration||calibration.mode!=='gcp4')){overlay.strokeStyle=result.stable?'#86f0b9':'#ffb36d';overlay.strokeRect(ref.x-8,ref.y-8,16,16);}
  const pixelSpeeds=result.vectors.map(v=>v.pixel_speed).sort((a,b)=>a-b);
  const pixelMiddle=Math.floor(pixelSpeeds.length/2);
  const pixelMedian=coverage>=.4&&pixelSpeeds.length?(pixelSpeeds[pixelMiddle]+pixelSpeeds[Math.ceil(pixelSpeeds.length/2)-1])/2:null;
  $('speedLabel').textContent=metric?'测区表面流速中位数':'补偿后图像速度中位数';
  $('speed').textContent=metric?(speed!==null?speed.toFixed(2)+' m/s':'— m/s'):(pixelMedian===null?'— px/s':pixelMedian.toFixed(1)+' px/s');
  $('coverage').textContent=Math.round(coverage*100)+'%';
  const direction=coverage>=.4?dominantDirection(result.vectors,metric):null;
  $('direction').textContent=direction===null?'—':compassAngle(direction);
  $('directionLabel').textContent=direction===null?'方向不集中或有效位移不足':metric?'水面坐标系 · +x 为 0°':'图像坐标 · 向右 0°，向上 90°';
  $('overlaySummary').hidden=false;
  $('overlaySummary').textContent=(metric?'流速':'图像速度')+' '+$('speed').textContent+' · 流向 '+$('direction').textContent+' · 测点 '+result.vectors.length+'/'+result.eligible+' · 数值单位 '+unit;
  const gcpActive=result.calibration_mode==='gcp4';
  if($('hudCard')?.dataset)$('hudCard').dataset.state=metric?'metric':(result.pose_gate_reason==='CAL_CONFIGURATION_CHANGED'||result.pose_gate_reason==='CAMERA_MOVED'?'warn':'preview');
  $('mode').textContent=metric?(gcpActive?(result.pose_mode==='fixed'?'四点GCP·固定':'四点GCP·稳像'):'定量估计'):(result.pose_gate_reason==='CAL_CONFIGURATION_CHANGED'?'缩放超限':result.pose_gate_reason==='CAMERA_MOVED'?'机位超限':'预览尺度');
  $('hint').textContent=!result.eligible?'有效重叠水域不足':coverage<.4?'有效纹理不足或反光干扰 · '+result.vectors.length+'/'+result.eligible+' 点':trusted?(gcpActive?(result.pose_mode==='fixed'?'尺度有效 · 固定机位 (四点GCP)':'尺度有效 · 岸基稳像补偿 (四点GCP)'):'尺度有效 · 固定机位'):(metric?'有效标定域内测点不足 40%':result.pose_gate_reason==='CAL_CONFIGURATION_CHANGED'?'检测到镜头缩放 (>1%)，请重新四点标定':result.pose_gate_reason==='CAMERA_MOVED'?'机位漂移超出稳像边界，暂时仅输出 px/s':'跟踪已确认水域 · 完成四点 GCP 或静稳标定可输出 m/s');
  if(lockWithheld){
    $('hint').textContent='表面纹理不足或疑似锁底，请开启浅水去底或补充示踪物';
    $('hudCard').dataset.state='warn';
  }
  if(result.ortho_gate_reason)$('hint').textContent={
    CAL_UNVERIFIED:'正射测速需确认四点共面标定', TIME_GAP:'视频时间断档 · 正在重新积累系综帧',
    TIME_TOO_SHORT:'有效帧间隔过短 · 正在重新积累系综帧', TIME_NON_MONOTONIC:'时间戳未递增 · 正在重新积累系综帧',
    ENSEMBLE_WARMUP:'正射系综 · 等待至少两组连续帧对',
  }[result.ortho_gate_reason]||'四点稳像质检未通过 · 正射尺度撤数';
  $('motionState').textContent=result.motion.mode==='compensated'?'运动补偿中':'未检测到明显移动';
  $('motionDetail').textContent=(result.motion.reference_source==='manual'?'手动岸点 ':'自动岸点 ')+result.motion.inliers+'/'+result.motion.total+' · 残差 '+result.motion.rms.toFixed(2)+' px';
  if($('preprocessDetail'))$('preprocessDetail').textContent=result.preprocess_mode==='temporal_median'?(result.preprocess_status==='active'?'浅水去河床 (中位背景激活)':'浅水去河床 (预热 '+Math.min(5,result.preprocess_frames||0)+'/5 帧)'):'原始灰度基线';
  if(result.sampling_mode){const lag=Math.max(0,video.currentTime-t);$('analysisStatus').textContent='分析 '+t.toFixed(2)+' s · '+result.measurement_width+'×'+result.measurement_height+' · '+Math.round(result.processing_ms)+' ms · 延迟 '+lag.toFixed(2)+' s · 缓冲淘汰 '+(result.dropped_frames||0)+' 帧';}
  const counts=result.near_zero_threshold_m_s===undefined?countMetricCells(result.vectors.map(v=>v.speed),result.eligible):null;
  latest={...result,...counts,flow_profile:result.flow_profile||activeFlowProfile()||'baseline',analysis_resolution:result.analysis_resolution||{low_w:w,low_h:h,high_w:w,high_h:h},...(regime?{flow_regime:regime}:{}),speed_m_s:speed,median_compensated_px_s:pixelMedian,dominant_direction_deg:direction,direction_reference:metric?'water_plane':'image',coverage,t,source:$('source').textContent,calibration:metric?calibration:null,reference:ref?{x:ref.x,y:ref.y}:null,width:w,height:h,water_polygon:waterPolygon.map(p=>({...p})),water_mask:waterMask,mask_source:waterAnchor?.source?waterAnchor.source+'_tracked':null};
  updatePoint();
  updateCplMeter(result.glare);
  updateAdvisory(result);
  updateStepPill();
  if(save&&captureState.phase==='sampling'&&latest.flow_profile===captureState.flowProfile){
    captureState.firstSampleAt??=performance.now();
    captureState.samples.push(latest);
  }
  const {water_mask,...sample}=latest;
  if(save)recordSample({...sample,status:coverage>=.4?'analyzed':'rejected',reason:coverage>=.4?null:'low_coverage',from_t:t-result.dt});
}
function releaseFrame(item){if(item.frame)item.frame.close();}
function clearFrameBuffer(){for(const item of frameBuffer)releaseFrame(item);frameBuffer=[];}
function stopFrameLoop(){
  loopEpoch++;
  cameraCadence=null;
  if(callback!==undefined&&video.cancelVideoFrameCallback)video.cancelVideoFrameCallback(callback);
  callback=undefined;
  if(flowWorker)flowWorker.terminate();flowWorker=null;workerReady=workerBusy=workerEnding=false;
  clearFrameBuffer();lastCaptured=lastSubmitted=null;droppedFrames=0;preferVideoFrame=true;
  compatibleOrthoFrames=[];compatibleRegimeFrames=[];
}
function startFrameLoop(){
  stopFrameLoop();
  if(typeof Worker==='function'&&typeof OffscreenCanvas==='function'&&waterAnchor){
    const epoch=loopEpoch,id=generation;
    flowWorker=new Worker('/flow_worker.js');
    flowWorker.onmessage=event=>{if(id===generation&&epoch===loopEpoch&&activeRun)handleWorkerMessage(event.data);};
    flowWorker.onerror=()=>{if(id===generation&&epoch===loopEpoch)forgetWater('后台测速线程失败，请重新分析');};
    flowWorker.postMessage({type:'init',anchor:waterAnchor,w:work.width,h:work.height,hw:captureCanvas.width,hh:captureCanvas.height});
    $('analysisStatus').textContent='后台测速线程正在初始化';
  }else $('analysisStatus').textContent=isOrthoProfile(activeFlowProfile())?'兼容模式 · 正射多帧测量':'兼容模式 · 单帧对低分辨率匹配';
  loop(generation,loopEpoch);
}
function captureSample(t){
  let item={t};
  if(preferVideoFrame&&typeof VideoFrame==='function'){
    try{item.frame=new VideoFrame(video,{timestamp:Math.round(t*1e6)});}catch(_){preferVideoFrame=false;}
  }
  if(!item.frame){captureCtx.drawImage(video,0,0,captureCanvas.width,captureCanvas.height);item.pixels=captureCtx.getImageData(0,0,captureCanvas.width,captureCanvas.height).data.buffer;}
  frameBuffer.push(item);
  while(frameBuffer.length>(isPtvProfile(activeFlowProfile())?15:5)){releaseFrame(frameBuffer.shift());droppedFrames++;}
}
function dispatchBatch(force=false){
  if(!flowWorker||!workerReady||workerBusy||!activeRun||frameBuffer.length<2||picking||drawing)return false;
  const t=frameBuffer.at(-1).t;
  if(!force&&lastSubmitted!==null&&t-lastSubmitted<.10)return false;
  // Do not build an unbounded result/upload queue if the local disk is slow.
  if(activeRun.pending.length>=64){$('analysisStatus').textContent='保存暂时跟不上，保留最新采样窗口';return false;}
  const frames=frameBuffer;frameBuffer=[];workerBusy=true;lastSubmitted=t;
  const transfer=frames.map(f=>f.frame||f.pixels);
  const preprocessMode=$('shallowDebed')?.checked?'temporal_median':'raw';
  try{flowWorker.postMessage({type:'analyze',frames,ref,calibration,preprocessMode,flowProfile:activeFlowProfile(),waterDepthM:waterDepth()},transfer);return true;}
  catch(error){
    for(const f of frames)releaseFrame(f);workerBusy=false;droppedFrames+=frames.length;
    if(frames.some(f=>f.frame)&&preferVideoFrame){preferVideoFrame=false;lastSubmitted=null;$('analysisStatus').textContent='切换至兼容的图像帧传输';return false;}
    forgetWater('发送分析帧失败：'+error.message);return false;
  }
}
function finishPlayback(){
  if(captureState.phase==='sampling')finalizeSteadyCapture();
  else if(captureState.phase==='countdown')cancelSteadyCapture();
  const discarded=droppedFrames+frameBuffer.length;
  stopFrameLoop();finishRun('视频播放结束',{dropped_frames:discarded});
  $('hint').textContent=latest?'视频结束 · 保留最后一组分析结果，可重新分析':'视频结束 · 未取得有效结果，可重新分析';
}
function handleWorkerMessage(message){
  if(message.kind==='ready'){workerReady=true;dispatchBatch(workerEnding);if(workerEnding&&!workerBusy)finishPlayback();return;}
  workerBusy=false;
  if(message.kind==='error'||message.kind==='lost'){forgetWater(message.reason);return;}
  lastMediaTime=message.t;
  if(message.kind==='rejected'){
    trackingFailures++;recordSample({status:'rejected',reason:message.reason,t:message.t,dropped_frames:droppedFrames});
    if(trackingFailures>=3){forgetWater('岸上定位不足或视角变化过大，请重新圈选水域');return;}
    clearResult('岸上定位暂时不足，正在尝试恢复');
  }else{
    trackingFailures=0;waterPolygon=message.region.polygon;waterMask=message.region.mask;waterAnchor.transform=message.transform;
    if(message.kind==='initializing'){
      clearResult(message.reason);paintPolygon();paintBankPoints();recordSample({status:'initializing',reason:message.reason,t:message.t,motion:message.motion});
    }else if((message.result.measurement_profile||null)===activeFlowProfile()){
      const result=message.result;result.dropped_frames=droppedFrames;
      lastPoseGate=result.pose_gate||null;
      if(calibration?.mode==='gcp4'||calibration?.homography){
        if(result.pose_gate?.invalidate){calibration=undefined;$('gcpConfirmed').checked=false;}
      }else if(ref&&!result.stable){ref=calibration=undefined;$('confirmed').checked=false;}
      render(result,message.t);
    }
  }
  dispatchBatch(workerEnding);
  if(workerEnding&&!workerBusy)finishPlayback();
}
function loop(id,epoch){
  if(id!==generation||epoch!==loopEpoch||!activeRun)return;
  callback=video.requestVideoFrameCallback((_,meta)=>{
    if(id!==generation||epoch!==loopEpoch||!activeRun)return;
    try{
      if(stream&&window.AndroidBridge?.readUsbAccessoryJson) observeUsbCameraCadence(meta);
      if(video.videoWidth&&video.videoHeight){
        const scale=Math.min(1,480/video.videoWidth,360/video.videoHeight);
        const w=Math.round(video.videoWidth*scale),h=Math.round(video.videoHeight*scale);
        if(w!==work.width||h!==work.height){canvas.width=work.width=w;canvas.height=work.height=h;forgetWater('请确认水域，尽量保留岸上纹理');}
        if(flowWorker&&!picking&&!drawing){
          if(lastCaptured!==null&&meta.mediaTime<lastCaptured-.15){forgetWater('视频时间跳变，请重新圈选');return;}
          if(lastCaptured===null||meta.mediaTime-lastCaptured>=.029){captureSample(meta.mediaTime);lastCaptured=meta.mediaTime;dispatchBatch();}
        }else if(!flowWorker&&(lastMediaTime===null||meta.mediaTime-lastMediaTime>=(isOrthoProfile(activeFlowProfile())?.067:.12)||meta.mediaTime<lastMediaTime-.15)){
          if(!picking&&!drawing){
            const gray=grayscale();
            lastMediaTime=meta.mediaTime;
            if(previous&&meta.mediaTime<previous.t-.15)forgetWater('视频时间跳变，请重新圈选');
            else processSample(gray,meta.mediaTime);
          }
        }
      }
    }catch(e){forgetWater('分析失败：'+e.message);}
    loop(id,epoch);
  });
}
function waitMedia(event){
  return new Promise((resolve,reject)=>{
    const timer=setTimeout(()=>{cleanup();reject(Error('视频读取超时'));},8000);
    function cleanup(){clearTimeout(timer);video.removeEventListener(event,ready);video.removeEventListener('error',fail);}
    function ready(){cleanup();resolve();}
    function fail(){cleanup();reject(Error('视频无法解码'));}
    video.addEventListener(event,ready,{once:true});video.addEventListener('error',fail,{once:true});
  });
}
function prepareFrame(){
  const scale=Math.min(1,480/video.videoWidth,360/video.videoHeight);
  canvas.width=work.width=Math.round(video.videoWidth*scale);
  canvas.height=work.height=Math.round(video.videoHeight*scale);
  const highScale=Math.min(1,960/video.videoWidth,720/video.videoHeight);
  captureCanvas.width=Math.round(video.videoWidth*highScale);captureCanvas.height=Math.round(video.videoHeight*highScale);
}
async function begin(label,id){
  if(!video.requestVideoFrameCallback)throw Error('请使用新版 Chrome 或 Edge');
  if(stream)await video.play();
  else{video.preload='auto';video.load();}
  if(video.readyState<2||!video.videoWidth)await waitMedia('loadeddata');
  if(id!==generation)return;
  if(!stream)video.pause();
  prepareFrame();
  $('source').textContent=label;$('welcome').hidden=true;$('water').disabled=$('autoWater').disabled=$('restart').disabled=$('manualBank').disabled=false;
  canvas.classList.add('inspect');clearResult($('manualBank').checked?'请先圈选完整水域，再指定岸点':'请圈选画面中的水域，确认后自动开始分析');
  if(!stream)startDrawing(true);
}
async function camera(){
  stop();const id=generation;$('welcome').hidden=false;$('source').textContent='申请相机';
  try{
    if(!navigator.mediaDevices?.getUserMedia)throw Error('此地址无法访问相机，请用本机 localhost 或 HTTPS');
    const next=await navigator.mediaDevices.getUserMedia({video:{facingMode:{ideal:'environment'}},audio:false});
    if(id!==generation){next.getTracks().forEach(t=>t.stop());return;}
    stream=next;video.srcObject=stream;await begin('实时相机',id);
  }catch(e){if(id===generation){$('source').textContent='相机未开启';$('hint').textContent='相机不可用，可打开视频：'+e.message;}}
}
$('start').onclick=camera;
$('change').onclick=()=>{stop();$('source').textContent='等待取景';$('welcome').hidden=false;};
$('file').onchange=async e=>{
  const file=e.target.files[0];if(!file)return;
  stop();const id=generation;$('welcome').hidden=false;$('source').textContent='正在读取 '+file.name;
  try{url=URL.createObjectURL(file);video.src=url;await begin(file.name,id);}
  catch(err){if(id===generation){$('source').textContent='视频读取失败';$('hint').textContent='无法播放此视频：'+err.message;}}
  e.target.value='';
};
video.addEventListener('ended',()=>{
  if(flowWorker&&activeRun){workerEnding=true;if(callback!==undefined)video.cancelVideoFrameCallback(callback);callback=undefined;dispatchBatch(true);if(!workerBusy&&workerReady)finishPlayback();}
  else finishPlayback();
});
function applyGcpCalibration(controlPoints,options={}){
  const w=work.width,h=work.height;
  const cal=calibrateHomography({
    water_plane_confirmed:options.water_plane_confirmed??true,
    control_points:controlPoints,
    poseMode:options.poseMode||$('poseMode').value||'compensated',
    sourceMode:options.sourceMode||'custom4',
    width_m:options.width_m??null,
    height_m:options.height_m??null,
    maxStaticMotionPx:options.maxStaticMotionPx,
    maxShiftPx:options.maxShiftPx,
    anchorTransform:options.anchorTransform||waterAnchor?.transform||identityMotion,
  },w,h,options);
  if(cal.ok){calibration=cal;ref=undefined;lastPoseGate=null;compatibleOrthoFrames=[];compatibleRegimeFrames=[];updateScaleChecks();}
  return cal;
}
function syncCalibrationDialog(){
  const mode=$('calMode').value||'gcp4';
  $('gcpControls').hidden=mode!=='gcp4';
  $('pinholeControls').hidden=mode==='gcp4';
  const shape=$('gcpShape').value||'rect';
  $('gcpRectInputs').hidden=shape!=='rect';
  $('gcpCustomInputs').hidden=shape==='rect';
}
function measureScaleCheck(cal,position,points,knownM){
  if(!Object.hasOwn(scaleLabels,position)||!Number.isFinite(knownM)||knownM<=0||points.length!==2)return null;
  const [a,b]=points.map(p=>projectHomography(p[0],p[1],cal));
  if(!a||!b)return null;
  const measuredM=Math.hypot(b[0]-a[0],b[1]-a[1]);
  if(!(measuredM>0))return null;
  const errorM=measuredM-knownM;
  return {position,image_px:points,known_m:knownM,measured_m:measuredM,error_m:errorM,signed_error_pct:100*errorM/knownM};
}
function scaleCheckText(check){
  return scaleLabels[check.position]+' '+check.measured_m.toFixed(3)+' / '+check.known_m.toFixed(3)+' m ('+check.signed_error_pct.toFixed(1)+'%)';
}
function updateScaleChecks(){
  $('scaleCheckBtn').disabled=calibration?.mode!=='gcp4';
  $('scaleCheckList').replaceChildren();
  for(const check of calibration?.scale_checks||[]){
    const item=document.createElement('li');
    item.textContent=scaleCheckText(check);
    $('scaleCheckList').append(item);
  }
}
function endScalePick(message){
  scalePick=null;
  syncSelectionControls();
  updateScaleChecks();
  $('hint').textContent=message;
  video.play().then(()=>{if(activeRun)startFrameLoop();}).catch(()=>{});
  openDrawer('tools');
}
$('scaleCheckBtn').onclick=()=>{
  const knownM=Number($('scaleCheckLength').value);
  if(calibration?.mode!=='gcp4'||!waterAnchor||captureState.phase!=='idle')return;
  if(!Number.isFinite(knownM)||knownM<=0){$('scaleCheckLength').reportValidity();return;}
  if(lastPoseGate&&!lastPoseGate.ok){$('hint').textContent='请在稳像通过后复核尺长';return;}
  const transform=composeMotion(calibration.anchorTransform||identityMotion,inverseMotion(waterAnchor.transform||identityMotion));
  scalePick={cal:calibration,position:$('scaleCheckPosition').value,knownM,transform,points:[]};
  stopFrameLoop();video.pause();syncSelectionControls();
  $('hint').textContent='请点击独立尺长的第一端，再点击第二端';
};
$('cancelScaleCheck').onclick=()=>endScalePick('已取消独立尺长复核');
document.addEventListener?.('keydown',e=>{if(e.key==='Escape'&&scalePick)endScalePick('已取消独立尺长复核');});
$('calMode').onchange=syncCalibrationDialog;
$('gcpShape').onchange=syncCalibrationDialog;
$('toggleTools').onclick=()=>{if(scalePick)endScalePick('已取消独立尺长复核');else{updateScaleChecks();openDrawer('tools');}};
$('toggleData').onclick=()=>openDrawer('data');
$('closeTools').onclick=()=>openDrawer(null);
$('closeData').onclick=()=>openDrawer(null);
$('hudToggle').onclick=()=>{
  const details=$('hudDetails');
  details.hidden=!details.hidden;
  $('hudToggle').setAttribute('aria-expanded',String(!details.hidden));
};
$('toggleMinimal').onclick=()=>setMinimalHud(!minimalHud);
$('restoreHud').onclick=()=>setMinimalHud(false);
$('closePoint').onclick=()=>{selected=null;$('pointBar').hidden=true;};
$('cancelGcp').onclick=()=>{
  gcpPicking=false;gcpDraft=[];pendingGcpSpec=null;syncSelectionControls();
  overlay.clearRect(0,0,canvas.width,canvas.height);paintPolygon();paintBankPoints();paintGcpQuad();
  if(activeRun)video.play().then(()=>{if(activeRun)startFrameLoop();}).catch(()=>{});
};
  $('settings').onclick=()=>{openDrawer(null);syncCalibrationDialog();updateTemplateUi();$('panel').showModal?.();};
$('pickGcp').onclick=e=>{
  if(!waterAnchor){e.preventDefault();alert('请先完成水域与岸点确认。');return;}
  if(!$('gcpConfirmed').checked){e.preventDefault();alert('请先勾选共面与无变焦确认。');return;}
  const shape=$('gcpShape').value||'rect',poseMode=$('poseMode').value||'compensated';
  let spec={shape,poseMode,startedAt:performance.now()};
  if(shape==='rect'){
    const wm=Number($('gcpWidth').value),lm=Number($('gcpLength').value);
    if(!(wm>0&&lm>0)){e.preventDefault();alert('请输入有效的矩形宽与长（大于 0 米）。');return;}
    spec.width_m=wm;spec.height_m=lm;
  }else{
    try{
      const arr=JSON.parse($('gcpWorldJson').value);
      if(!Array.isArray(arr)||arr.length!==4||arr.some(p=>!Array.isArray(p)||p.length!==2||!Number.isFinite(Number(p[0]))||!Number.isFinite(Number(p[1]))))throw Error('格式需为 4 对 [x,y] 坐标');
      spec.worldPoints=arr.map(p=>[Number(p[0]),Number(p[1])]);
    }catch(err){e.preventDefault();alert('世界坐标解析失败：'+err.message);return;}
  }
  stopFrameLoop();video.pause();picking=false;gcpPicking=true;gcpDraft=[];pendingGcpSpec=spec;calibration=undefined;ref=undefined;
  syncSelectionControls();clearResult('请在画面依次点击第 1 / 4 个共面水面控制点');
  overlay.clearRect(0,0,canvas.width,canvas.height);paintPolygon();paintBankPoints();paintGcpQuad();
};
$('drawerTools').hidden=$('drawerData').hidden=$('hudDetails').hidden=$('contextBar').hidden=$('pointBar').hidden=$('restoreHud').hidden=true;
for(const id of ['stepPill','advisoryPill','cplMeter','captureStatusPill','loupe','applyTemplatePoints'])if($(id))$(id).hidden=true;
$('reference').onclick=e=>{
  const c={height:Number($('height').value),pitch:Number($('pitch').value),roll:Number($('roll').value),fov:Number($('fov').value)};
  if(!$('confirmed').checked||!(c.height>0&&c.pitch>0&&c.pitch<=90&&c.fov>0&&c.fov<170&&Math.abs(c.roll)<=180)||video.paused||!waterAnchor){e.preventDefault();alert('请先圈选水域、保持机位稳定，并填写已核对的镜头参数。');return;}
  stopFrameLoop();calibration=c;ref=undefined;picking=true;syncSelectionControls();clearResult('点击取景画面中的岸上静止纹理');
};
function updatePoint(){
  if(!selected||!latest||!!ref&&!latest.stable)return;
  const ortho=Number.isInteger(selected.row)&&Number.isInteger(selected.column);
  const v=latest.vectors.find(v=>ortho?v.row===selected.row&&v.column===selected.column:v.x===selected.x&&v.y===selected.y);
  if(!v){$('pointDetail').textContent='该测点当前无法可靠跟踪。';return;}
  const angle=(Math.atan2(Number.isFinite(v.speed)?v.vy:-v.dy,Number.isFinite(v.speed)?v.vx:v.dx)*180/Math.PI+360)%360;
  const support=ortho?v.temporal_support+' 组系综帧对':v.temporal_support===2?'双帧对一致':'单帧对';
  $('pointDetail').textContent='测点 ('+Math.round(v.x)+', '+Math.round(v.y)+') · '+(Number.isFinite(v.speed)?v.speed.toFixed(3)+' m/s':v.pixel_speed.toFixed(1)+' 图像 px/s')+' · '+(v.dx||v.dy?'方向 '+angle.toFixed(0)+'°（平面或图像向右为 0°）':'未检测到位移')+' · 匹配 '+v.score.toFixed(2)+(v.dt_s?' · 帧间隔 '+Math.round(v.dt_s*1000)+' ms · '+support:'');
}
async function startAnalysis(selection){
  const id=generation;
  stopFrameLoop();
  finishRun('重新启动分析');trackingFailures=0;
  waterAnchor={...selection,transform:identityMotion};
  waterPolygon=selection.region.polygon;waterMask=selection.region.mask;
  ref=calibration=undefined;$('confirmed').checked=false;$('gcpConfirmed').checked=false;selected=null;picking=false;gcpPicking=false;gcpDraft=[];pendingGcpSpec=null;lastPoseGate=null;
  pendingSelection=null;bankDraft=[];setBankPicking(false);setDrawing(false);openDrawer(null);clearResult('正在定位并分析已圈选水域');paintPolygon();paintBankPoints();
  lastMediaTime=selection.t;
  previous={gray:selection.gray,t:selection.t,transform:identityMotion,region:selection.region};
  beginRun(selection);
  const run=activeRun;
  recordSample({status:'initializing',reason:selection.referenceSource==='manual'?'确认手动岸点并启动分析':'确认水域并启动分析',t:selection.t});
  try{
    await video.play();
    if(id!==generation||activeRun!==run)return;
    startFrameLoop();
  }catch(error){
    if(id!==generation)return;
    recordSample({status:'rejected',reason:'播放失败：'+error.message,t:selection.t});
    finishRun('播放失败');clearResult('无法开始播放，请点击重新分析：'+error.message);
  }
}
function startDrawing(auto){
  if(!video.videoWidth)return;
  picking=false;assisted=auto;proposedMask=null;
  if(!drawing)resumeAfterDrawing=!video.paused;
  stopFrameLoop();video.pause();draft=[];assistPrompts=[];assistPixels=null;setDrawing(true);
  clearResult(auto?'正在生成水域候选':'沿水面边界依次点击，至少三个点，再点击确认水域');
  if(auto){
    setAssistMode(true);
    try{ctx.drawImage(video,0,0,work.width,work.height);assistPixels=ctx.getImageData(0,0,work.width,work.height).data;updateAssist();}
    catch(error){$('hint').textContent='候选生成失败，可以改用手动圈选：'+error.message;}
  }
}
function setAssistMode(water){
  assistPositive=water;$('addWater').setAttribute('aria-pressed',String(water));$('removeLand').setAttribute('aria-pressed',String(!water));
}
function updateAssist(){
  if(!assistPixels)return;
  const w=work.width,h=work.height;
  proposedMask=segmentWater(assistPixels,w,h,assistPrompts);
  const area=proposedMask.reduce((sum,v)=>sum+v,0);
  let eligible=0;
  for(let y=16;y<h-15;y+=step)for(let x=16;x<w-15;x+=step)if(maskPatch(x,y,proposedMask,w,h))eligible++;
  $('assistInfo').textContent='颜色、纹理与边界联合候选 · 水域 '+(100*area/(w*h)).toFixed(1)+'% · 潜在测点 '+eligible;
  $('hint').textContent=eligible<3?'候选不足，请补入水面或手动圈选':area>.85*w*h?'候选接近全画面，请核对岸地并排除误选':'检查水域轮廓；点击补入水面或排除岸地，再确认';
  overlay.clearRect(0,0,canvas.width,canvas.height);paintPolygon();
}
$('addWater').onclick=()=>setAssistMode(true);
$('removeLand').onclick=()=>setAssistMode(false);
$('resetAssist').onclick=()=>{assistPrompts=[];updateAssist();};
function prepareBankSelection(selection){
  stopFrameLoop();video.pause();finishRun('重新选择岸点');
  waterAnchor=null;pendingSelection=selection;bankDraft=[];picking=false;
  waterPolygon=selection.region.polygon;waterMask=selection.region.mask;
  setBankPicking(true);setDrawing(false);
  clearResult('请点击至少4个稳定岸点，分散在两岸及画面上下（推荐固定标志、岩石）');paintPolygon();
}
$('manualBank').onchange=()=>{$('bankInstruction').textContent=bankInstruction();};
$('undoBank').onclick=()=>{bankDraft.pop();setBankPicking(true);overlay.clearRect(0,0,canvas.width,canvas.height);paintPolygon();paintBankPoints();};
$('cancelBank').onclick=()=>{
  pendingSelection=null;bankDraft=[];waterPolygon=[];waterMask=null;setBankPicking(false);clearResult('请重新圈选完整水域');
};
$('finishBank').onclick=()=>{
  if(!pendingSelection||!distributed(bankDraft,work.width,work.height,4)){$('hint').textContent='至少4个非共线岸点，请在两岸及上下分散选取';return;}
  ref=calibration=undefined;$('confirmed').checked=false;$('gcpConfirmed').checked=false;gcpPicking=false;gcpDraft=[];pendingGcpSpec=null;lastPoseGate=null;
  savedSelection={...pendingSelection,features:bankDraft.map(p=>({...p})),referenceSource:'manual'};
  startAnalysis(savedSelection);
};
$('water').onclick=()=>startDrawing(false);
$('autoWater').onclick=()=>startDrawing(true);
$('undo').onclick=()=>{if(assisted){assistPrompts.pop();updateAssist();return;}draft.pop();overlay.clearRect(0,0,canvas.width,canvas.height);paintPolygon();};
$('cancelMask').onclick=async()=>{
  setDrawing(false);selected=null;clearResult(activeRun?'恢复当前分析':'请圈选画面中的水域');paintPolygon();
  if(resumeAfterDrawing){
    try{await video.play();if(activeRun)startFrameLoop();}
    catch(error){$('hint').textContent='播放失败：'+error.message;}
  }
};
$('finish').onclick=()=>{
  if(assisted?!proposedMask||!proposedMask.some(Boolean):draft.length<3){$('hint').textContent='请先选择有效水域';return;}
  const region={mask:assisted?proposedMask:null,polygon:assisted?[]:draft.map(p=>({...p}))};
  const gray=grayscale(),w=work.width,h=work.height;
  const area=regionMask(region,w,h).reduce((n,v)=>n+v,0);
  if(area<step*step*2){$('hint').textContent='水域面积过小，请重新选择';return;}
  let eligible=0;
  for(let y=16;y<h-15;y+=step)for(let x=16;x<w-15;x+=step)if(regionPatch(x,y,region,w,h))eligible++;
  if(eligible<3){$('hint').textContent='圈选水域碎片过多或过窄，没有足够的完整测点窗口；请改用手动圈选完整水面';return;}
  const selection={gray,region,transform:identityMotion,area,t:video.currentTime,
    source:assisted?'user_confirmed_interactive_graph_cut':'manual_confirmed_polygon',segmentationPrompts:assisted?assistPrompts.map(p=>({...p})):[]};
  if($('manualBank').checked){prepareBankSelection(selection);return;}
  const features=chooseStaticFeatures(gray,region,w,h);
  if(!distributed(features,w,h)){
    $('hint').textContent='水域外分散的纹理太少，请重新取景，保留岸上稳定参照再确认';return;
  }
  waterMask=region.mask;waterPolygon=region.polygon;ref=calibration=undefined;$('confirmed').checked=false;
  savedSelection={...selection,features,referenceSource:'automatic'};
  startAnalysis(savedSelection);
};
async function restartAnalysis(){
  if(starting||!video.videoWidth)return;
  starting=true;$('restart').disabled=true;const id=generation;
  const w=work.width,h=work.height;
  stopFrameLoop();video.pause();finishRun('用户重新分析');setDrawing(false);picking=false;gcpPicking=false;gcpDraft=[];pendingGcpSpec=null;
  try{
    if(!stream){
      const target=savedSelection?.t??0;
      if(video.ended||Math.abs(video.currentTime-target)>.005){
        const ready=waitMedia('seeked');video.currentTime=target;await ready;
      }
      if(id!==generation)return;
      if(savedSelection){await startAnalysis(savedSelection);}
      else{forgetWater('已回到视频开头，请圈选水域后开始分析');}
    }else if(waterAnchor){
      const region={polygon:waterPolygon,mask:waterMask},gray=grayscale(),w=work.width,h=work.height;
      if(waterAnchor.referenceSource==='manual'){
        prepareBankSelection({gray,region,area:regionMask(region,w,h).reduce((n,v)=>n+v,0),source:waterAnchor.source,t:video.currentTime,transform:identityMotion});return;
      }
      const features=chooseStaticFeatures(gray,region,w,h);
      if(!distributed(features,w,h)){forgetWater('请重新圈选水域，保留岸上稳定纹理');await video.play();return;}
      savedSelection={gray,region,features,area:regionMask(region,w,h).reduce((n,v)=>n+v,0),
        source:waterAnchor.source,t:video.currentTime,transform:identityMotion};
      await startAnalysis(savedSelection);
    }else{forgetWater('请圈选当前画面中的水域');await video.play();}
  }catch(error){if(id===generation)clearResult('重新分析失败：'+error.message);}
  finally{if(id===generation){starting=false;$('restart').disabled=false;}}
}
$('restart').onclick=restartAnalysis;
for(const id of ['showValues','showRejected'])$(id).onchange=()=>{if(latest&&waterAnchor)render(latest,latest.t,false);};
$('heatmap').onchange=()=>{
  if($('heatmap').checked)$('regimeOverlay').checked=false;
  if(latest&&waterAnchor)render(latest,latest.t,false);
};
$('regimeOverlay').onchange=()=>{
  if($('regimeOverlay').checked)$('heatmap').checked=false;
  if(latest&&waterAnchor)render(latest,latest.t,false);
  else updateRegimeHud(null,$('regimeOverlay').checked&&!$('orthoEnsembleMode').checked?'分区需正射':null);
};
$('orthoEnsembleMode').onchange=()=>{
  if ($('orthoEnsembleMode').checked&&!isOrthoProfile(requestedFlowProfile)) requestedFlowProfile=ORTHO_FLOW_PROFILE;
  if (!$('orthoEnsembleMode').checked&&isOrthoProfile(requestedFlowProfile)) requestedFlowProfile=null;
  $('flowProfileSelect').value=activeFlowProfile()||'baseline';
  compatibleOrthoFrames=[];compatibleRegimeFrames=[];
  cancelSteadyCapture();
  clearResult($('orthoEnsembleMode').checked?'正射算法待测 · 需要四点共面标定':'已切换测速算法');
  paintPolygon();paintBankPoints();paintGcpQuad();
};
$('flowProfileSelect').onchange=()=>{
  const profile=$('flowProfileSelect').value;
  requestedFlowProfile=isOrthoProfile(profile)||profile===ROBUST_FLOW_PROFILE?profile:null;
  $('orthoEnsembleMode').checked=isOrthoProfile(profile);
  $('orthoEnsembleMode').onchange();
};
for(const [input,other] of [['waterDepthInput','calWaterDepthInput'],['calWaterDepthInput','waterDepthInput']]){
  $(input).oninput=()=>{
    $(other).value=$(input).value;
    if(latest&&waterAnchor)render(latest,latest.t,false);
  };
}
if($('shallowDebed'))$('shallowDebed').onchange=()=>{
  advisoryDismissed.bedlock=true;
  if($('advisoryPill'))$('advisoryPill').hidden=true;
  if($('preprocessDetail'))$('preprocessDetail').textContent=$('shallowDebed').checked?'浅水去河床 (待启动)':'原始灰度基线';
  if(latest&&waterAnchor)render(latest,latest.t,false);
};
if($('glareOverlay'))$('glareOverlay').onchange=()=>{
  advisoryDismissed.glare=true;
  if($('advisoryPill'))$('advisoryPill').hidden=true;
  updateCplMeter(latest?.glare||null);
  if(latest&&waterAnchor)render(latest,latest.t,false);
};
if($('outdoorMode'))$('outdoorMode').onchange=()=>{
  document.body?.classList?.toggle('outdoor-mode',!!$('outdoorMode').checked);
  if(latest&&waterAnchor)render(latest,latest.t,false);
};
function canvasClientToXY(e){
  const r=canvas.getBoundingClientRect(),scale=Math.min(r.width/canvas.width,r.height/canvas.height);
  const x=Math.round((e.clientX-r.left-(r.width-canvas.width*scale)/2)/scale);
  const y=Math.round((e.clientY-r.top-(r.height-canvas.height*scale)/2)/scale);
  return {x,y,r,scale};
}
function hideLoupe(){if(loupe)loupe.hidden=true;}
function showLoupeAt(clientX,clientY){
  if(!loupe||!loupeCtx||!(canvas.width>0&&canvas.height>0))return;
  const {x,y,r}=canvasClientToXY({clientX,clientY});
  if(x<0||y<0||x>=canvas.width||y>=canvas.height){hideLoupe();return;}
  loupe.hidden=false;
  const lx=Math.max(12,Math.min((r.width||844)-132,clientX-r.left-60));
  const ly=clientY-r.top>150?clientY-r.top-138:clientY-r.top+24;
  if(loupe.style){loupe.style.left=lx+'px';loupe.style.top=ly+'px';}
  loupeCtx.clearRect(0,0,120,120);
  loupeCtx.fillStyle='#090d14';loupeCtx.fillRect(0,0,120,120);
  const vw=video.videoWidth||work.width,vh=video.videoHeight||work.height;
  if(vw>0&&vh>0&&video.readyState>=2){
    const sx=x/canvas.width*vw,sy=y/canvas.height*vh,crop=Math.max(24,Math.round(vw/14));
    try{loupeCtx.drawImage(video,sx-crop/2,sy-crop/2,crop,crop,0,0,120,120);}catch(_){}
  }
  loupeCtx.strokeStyle='rgba(110,243,207,.9)';loupeCtx.lineWidth=1.2;
  loupeCtx.beginPath();loupeCtx.moveTo(60,0);loupeCtx.lineTo(60,120);loupeCtx.moveTo(0,60);loupeCtx.lineTo(120,60);loupeCtx.stroke();
  loupeCtx.fillStyle='rgba(0,0,0,.62)';loupeCtx.fillRect(24,96,72,18);
  loupeCtx.fillStyle='#9ff8e0';loupeCtx.font='600 10px monospace';loupeCtx.textAlign='center';loupeCtx.fillText(x+','+y,60,108);
}
function handleCanvasPoint(x,y){
  if(x<0||y<0||x>=canvas.width||y>=canvas.height)return;
  if(scalePick){
    if(scalePick.cal!==calibration){endScalePick('标定已变更，请重新复核');return;}
    const p=transformPoint(scalePick.transform,x,y);
    scalePick.points.push([p.x,p.y]);
    if(scalePick.points.length===1){$('hint').textContent='请点击独立尺长的另一端';return;}
    const check=measureScaleCheck(calibration,scalePick.position,scalePick.points,scalePick.knownM);
    if(check){
      calibration.scale_checks=(calibration.scale_checks||[]).filter(item=>item.position!==check.position);
      calibration.scale_checks.push(check);
    }
    endScalePick(check?'已记录独立尺长复核':'请选取标定域内的两个不同端点');
    return;
  }
  if(bankPicking){
    if(!pendingSelection)return;
    if(bankDraft.length>=12){$('hint').textContent='最多12个岸点，可撤销或确认';return;}
    const feature=manualFeature(pendingSelection.gray,pendingSelection.region,work.width,work.height,x,y,bankDraft);
    if(feature.error){$('hint').textContent=feature.error;return;}
    bankDraft.push(feature);setBankPicking(true);overlay.clearRect(0,0,canvas.width,canvas.height);paintPolygon();paintBankPoints();
    $('hint').textContent=$('finishBank').disabled?'继续选择分散的静止岸点（已选 '+bankDraft.length+' 个）':'岸点分布符合要求，可继续选点或确认分析';return;
  }
  if(drawing){
    if(assisted){
      if(assistPrompts.length>=40){$('hint').textContent='提示点已达上限，可撤销或重置候选';return;}
      assistPrompts.push({x,y,water:assistPositive});updateAssist();return;
    }else draft.push({x,y});
    overlay.clearRect(0,0,canvas.width,canvas.height);paintPolygon();return;
  }
  if(gcpPicking){
    if(!pendingGcpSpec||!waterAnchor)return;
    gcpDraft.push({x,y});
    overlay.clearRect(0,0,canvas.width,canvas.height);paintPolygon();paintBankPoints();paintGcpQuad();
    if(gcpDraft.length<4){
      $('hint').textContent='已选取 '+gcpDraft.length+' / 4 个控制点，请按顺序点击第 '+(gcpDraft.length+1)+' 个点';
      return;
    }
    const spec=pendingGcpSpec;
    const controls=spec.shape==='rect'?rectGcpControls(gcpDraft,spec.width_m,spec.height_m):gcpDraft.map((p,i)=>({image_px:[p.x,p.y],world_m:spec.worldPoints[i]}));
    const cal=applyGcpCalibration(controls,{poseMode:spec.poseMode,sourceMode:spec.shape,width_m:spec.width_m,height_m:spec.height_m,anchorTransform:waterAnchor.transform});
    if(!cal.ok){
      gcpDraft=[];overlay.clearRect(0,0,canvas.width,canvas.height);paintPolygon();paintBankPoints();
      $('hint').textContent='四点标定失败（'+cal.reason+'）：请确保凸四边形、非共线且无退化短边后重新选取 4 点';
      return;
    }
    cal.calibration_elapsed_ms=Math.round(performance.now()-spec.startedAt);
    gcpPicking=false;gcpDraft=[];pendingGcpSpec=null;syncSelectionControls();
    clearResult('四点 GCP 标定已激活（'+cal.poseMode+'）');paintPolygon();paintBankPoints();paintGcpQuad();
    video.play().then(()=>{if(activeRun)startFrameLoop();}).catch(err=>{$('hint').textContent='播放恢复失败：'+err.message;});
    return;
  }
  if(!picking){
    if(activeDrawer)openDrawer(null);
    const points=latest?.vectors||[];
    const near=points.reduce((best,v)=>Math.hypot(v.x-x,v.y-y)<Math.hypot((best?.x??Infinity)-x,(best?.y??Infinity)-y)?v:best,null);
    const bad=latest?.rejected?.find(p=>Math.hypot(p.x-x,p.y-y)<step/2);
    if(bad&&(!near||Math.hypot(bad.x-x,bad.y-y)<Math.hypot(near.x-x,near.y-y))){selected=null;const reasons={weak_texture:'纹理不足',low_correlation:'纹理变化或反光干扰',ambiguous_peak:'匹配位置不明确',search_limit:'位移超出搜索范围',forward_backward:'正反向匹配不一致',temporal_disagreement:'多帧速度不一致',single_pair_low_confidence:'单帧对匹配质量不足',boundary:'水域边界不满足窗口要求',NMT_OUTLIER:'NMT 邻域速度离群'};$('pointDetail').textContent='拒测点 ('+Math.round(bad.x)+', '+Math.round(bad.y)+') · '+(reasons[bad.reason]||bad.reason);$('pointBar').hidden=false;return;}
    if(near&&Math.hypot(near.x-x,near.y-y)<step){selected={x:near.x,y:near.y,row:near.row,column:near.column};updatePoint();$('pointBar').hidden=false;}
    else{$('pointBar').hidden=true;}
    return;
  }
  if(!dryPatch(x,y,regionMask({polygon:waterPolygon,mask:waterMask},work.width,work.height),work.width,work.height,radius+search+2)){$('hint').textContent='请选择远离水域边界且有纹理的静止岸上区域';return;}
  const gray=grayscale(),pose=estimateMotion(waterAnchor,gray,work.width,work.height);
  if(!pose){$('hint').textContent='定位失败，请保持机位或重新圈选';return;}
  ref={x,y,gray,transform:pose.transform};picking=false;syncSelectionControls();clearResult('核查静止参照');startFrameLoop();
}
canvas.addEventListener?.('pointerdown',e=>{
  if(e.button>0||!(gcpPicking||bankPicking||(drawing&&!assisted)))return;
  pointerActive=true;canvas.setPointerCapture?.(e.pointerId);showLoupeAt(e.clientX,e.clientY);
});
canvas.addEventListener?.('pointermove',e=>{
  if(!pointerActive)return;
  showLoupeAt(e.clientX,e.clientY);
});
canvas.addEventListener?.('pointerup',e=>{
  if(!pointerActive)return;
  pointerActive=false;hideLoupe();
  const {x,y}=canvasClientToXY(e);
  suppressNextClick=true;setTimeout(()=>{suppressNextClick=false;},80);
  handleCanvasPoint(x,y);
});
canvas.addEventListener?.('pointercancel',()=>{pointerActive=false;hideLoupe();});
canvas.onclick=e=>{
  if(suppressNextClick){suppressNextClick=false;return;}
  const {x,y}=canvasClientToXY(e);
  handleCanvasPoint(x,y);
};

// ===== 光学反光过曝 / CPL 消光条 / 工况轻量提示 / 步骤引导 =====
function paintGlareZebra(){
  if(!$('glareOverlay')?.checked||!(work.width>0&&work.height>0))return;
  if(!video.videoWidth&&!latest?.glare)return;
  let rgba=null;
  try{
    if(video.readyState>=2){ctx.drawImage(video,0,0,work.width,work.height);rgba=ctx.getImageData(0,0,work.width,work.height).data;}
  }catch(_){}
  if(!rgba)return;
  const w=work.width,h=work.height,mask=waterPolygon.length||waterMask?regionMask({polygon:waterPolygon,mask:waterMask},w,h):null;
  overlay.save();
  overlay.fillStyle='rgba(255,176,58,.42)';
  for(let y=0;y<h;y+=2)for(let x=0;x<w;x+=2){
    const idx=y*w+x;
    if(mask&&!mask[idx])continue;
    const g=.299*rgba[4*idx]+.587*rgba[4*idx+1]+.114*rgba[4*idx+2];
    if(g>=250&&((x+y)&2))overlay.fillRect(x,y,2,2);
  }
  overlay.restore();
}
function updateCplMeter(glare){
  const el=$('cplMeter');if(!el)return;
  const active=!!$('glareOverlay')?.checked&&!!waterAnchor;
  el.hidden=!active;
  if(!active)return;
  const pct=(glare?.glare_ratio||0)*100;
  if($('cplPercent'))$('cplPercent').textContent=pct.toFixed(1)+'%';
  if($('cplFill')?.style)$('cplFill').style.width=Math.min(100,pct*5).toFixed(0)+'%';
  let level='ok',status='消光良好';
  if(pct>=10){level='high';status='强耀斑过曝 · 旋调 CPL';}
  else if(pct>=3){level='warn';status='轻度反光 · 可微调 CPL';}
  if(el.dataset)el.dataset.level=level;
  if($('cplStatus'))$('cplStatus').textContent=status;
}
function updateAdvisory(result){
  const pill=$('advisoryPill');if(!pill)return;
  if(minimalHud||captureState.phase!=='idle'){pill.hidden=true;return;}
  const glareRatio=result?.glare?.glare_ratio||0;
  const bedlockRatio=result?.bedlock_ratio||0;
  if(glareRatio>=0.08&&!$('glareOverlay')?.checked&&!advisoryDismissed.glare){
    advisoryKind='glare';
    $('advisoryText').textContent='水面过曝 '+(glareRatio*100).toFixed(1)+'%，建议旋调 CPL';
    $('advisoryAction').textContent='开启消光辅助';
    if($('advisoryAction')?.dataset)$('advisoryAction').dataset.kind='glare';
    pill.hidden=false;return;
  }
  if(bedlockRatio>=0.25&&(result?.vectors?.length||0)>=6&&!$('shallowDebed')?.checked&&!advisoryDismissed.bedlock){
    advisoryKind='bedlock';
    $('advisoryText').textContent='低速比重偏高 ('+Math.round(bedlockRatio*100)+'%)，若见水底可去底';
    $('advisoryAction').textContent='开启浅水去底';
    if($('advisoryAction')?.dataset)$('advisoryAction').dataset.kind='bedlock';
    pill.hidden=false;return;
  }
  advisoryKind=null;
  pill.hidden=true;
}
if($('advisoryAction'))$('advisoryAction').onclick=()=>{
  const kind=$('advisoryAction').dataset?.kind||advisoryKind;
  if(kind==='glare'&&$('glareOverlay')){$('glareOverlay').checked=true;$('glareOverlay').onchange();}
  else if(kind==='bedlock'&&$('shallowDebed')){$('shallowDebed').checked=true;$('shallowDebed').onchange();}
};
if($('advisoryDismiss'))$('advisoryDismiss').onclick=()=>{
  const kind=$('advisoryAction')?.dataset?.kind||advisoryKind;
  if(kind==='glare')advisoryDismissed.glare=true;
  if(kind==='bedlock')advisoryDismissed.bedlock=true;
  $('advisoryPill').hidden=true;
};
function updateStepPill(){
  const pill=$('stepPill');if(!pill)return;
  const s1=!!waterAnchor,s2=!!(calibration&&calibration.mode==='gcp4'),s3=!!lastReceipt;
  const activeCtx=drawing||bankPicking||picking||gcpPicking;
  const hasMedia=!!video.videoWidth||s1;
  pill.hidden=!hasMedia||minimalHud||activeCtx||(s1&&s2&&s3);
  const st=(el,done,cur)=>{if(el?.dataset)el.dataset.state=done?'done':(cur?'active':'pending');};
  st($('stepWater'),s1,!s1);
  st($('stepCal'),s2,s1&&!s2);
  st($('stepCapture'),s3,s1&&s2&&!s3);
}
if($('stepWater'))$('stepWater').onclick=()=>{if(video.videoWidth)startDrawing(true);};
if($('stepCal'))$('stepCal').onclick=()=>{$('settings').click();};
if($('stepCapture'))$('stepCapture').onclick=()=>startSteadyCapture();

// ===== 纯 JS 回退 SHA-256（保障 HTTP / 离线环境可生成 64 位摘要）=====
function sha256SyncHex(str){
  const bytes=typeof TextEncoder==='function'?new TextEncoder().encode(str):Uint8Array.from(unescape(encodeURIComponent(str)),c=>c.charCodeAt(0));
  const K=new Uint32Array([0x428a2f98,0x71374491,0xb5c0fbcf,0xe9b5dba5,0x3956c25b,0x59f111f1,0x923f82a4,0xab1c5ed5,0xd807aa98,0x12835b01,0x243185be,0x550c7dc3,0x72be5d74,0x80deb1fe,0x9bdc06a7,0xc19bf174,0xe49b69c1,0xefbe4786,0x0fc19dc6,0x240ca1cc,0x2de92c6f,0x4a7484aa,0x5cb0a9dc,0x76f988da,0x983e5152,0xa831c66d,0xb00327c8,0xbf597fc7,0xc6e00bf3,0xd5a79147,0x06ca6351,0x14292967,0x27b70a85,0x2e1b2138,0x4d2c6dfc,0x53380d13,0x650a7354,0x766a0abb,0x81c2c92e,0x92722c85,0xa2bfe8a1,0xa81a664b,0xc24b8b70,0xc76c51a3,0xd192e819,0xd6990624,0xf40e3585,0x106aa070,0x19a4c116,0x1e376c08,0x2748774c,0x34b0bcb5,0x391c0cb3,0x4ed8aa4a,0x5b9cca4f,0x682e6ff3,0x748f82ee,0x78a5636f,0x84c87814,0x8cc70208,0x90befffa,0xa4506ceb,0xbef9a3f7,0xc67178f2]);
  const H=new Uint32Array([0x6a09e667,0xbb67ae85,0x3c6ef372,0xa54ff53a,0x510e527f,0x9b05688c,0x1f83d9ab,0x5be0cd19]);
  const l=bytes.length,total=Math.ceil((l+9)/64)*64,pad=new Uint8Array(total);
  pad.set(bytes);pad[l]=0x80;
  const view=new DataView(pad.buffer);view.setUint32(total-4,(l*8)>>>0,false);view.setUint32(total-8,Math.floor(l*8/2**32),false);
  const W=new Uint32Array(64),rotr=(x,n)=>(x>>>n)|(x<<(32-n));
  for(let i=0;i<total;i+=64){
    for(let t=0;t<16;t++)W[t]=view.getUint32(i+t*4,false);
    for(let t=16;t<64;t++){
      const s0=rotr(W[t-15],7)^rotr(W[t-15],18)^(W[t-15]>>>3);
      const s1=rotr(W[t-2],17)^rotr(W[t-2],19)^(W[t-2]>>>10);
      W[t]=(W[t-16]+s0+W[t-7]+s1)>>>0;
    }
    let [a,b,c,d,e,f,g,h]=H;
    for(let t=0;t<64;t++){
      const S1=rotr(e,6)^rotr(e,11)^rotr(e,25),ch=(e&f)^((~e)&g),t1=(h+S1+ch+K[t]+W[t])>>>0;
      const S0=rotr(a,2)^rotr(a,13)^rotr(a,22),maj=(a&b)^(a&c)^(b&c),t2=(S0+maj)>>>0;
      h=g;g=f;f=e;e=(d+t1)>>>0;d=c;c=b;b=a;a=(t1+t2)>>>0;
    }
    H[0]=(H[0]+a)>>>0;H[1]=(H[1]+b)>>>0;H[2]=(H[2]+c)>>>0;H[3]=(H[3]+d)>>>0;
    H[4]=(H[4]+e)>>>0;H[5]=(H[5]+f)>>>0;H[6]=(H[6]+g)>>>0;H[7]=(H[7]+h)>>>0;
  }
  return Array.from(H,v=>v.toString(16).padStart(8,'0')).join('');
}
async function sha256Hex(str){
  if(typeof crypto!=='undefined'&&crypto?.subtle?.digest&&typeof TextEncoder==='function'){
    try{
      const buf=await crypto.subtle.digest('SHA-256',new TextEncoder().encode(str));
      return Array.from(new Uint8Array(buf),b=>b.toString(16).padStart(2,'0')).join('');
    }catch(_){}
  }
  return sha256SyncHex(str);
}

// ===== 站点 GCP 坐标模板保存 / 导入 =====
function updateTemplateUi(){
  const btn=$('applyTemplatePoints');if(!btn)return;
  const ready=!!loadedGcpTemplate?.image_px_4&&!!waterAnchor;
  btn.hidden=!ready;
}
function parseGcpTemplate(text){
  let data;
  try{data=JSON.parse(text);}catch(err){return {ok:false,reason:'模板 JSON 解析失败：'+err.message};}
  if(!data||data.schema!=='flow_vis_gcp4_site_v1')return {ok:false,reason:'不支持的模板格式（需 flow_vis_gcp4_site_v1）'};
  const shape=data.shape==='custom'?'custom':'rect';
  const poseMode=data.pose_mode==='fixed'?'fixed':'compensated';
  let worldPoints=null;
  if(shape==='rect'){
    const w=Number(data.width_m),l=Number(data.height_m);
    if(!(w>0&&l>0))return {ok:false,reason:'矩形模板缺少有效的 width_m / height_m'};
    worldPoints=[[0,0],[w,0],[w,l],[0,l]];
  }else{
    if(!Array.isArray(data.world_points)||data.world_points.length!==4||data.world_points.some(p=>!Array.isArray(p)||p.length!==2||!Number.isFinite(Number(p[0]))||!Number.isFinite(Number(p[1])))){
      return {ok:false,reason:'自定义模板需提供 4 组 [x,y] 世界坐标'};
    }
    worldPoints=data.world_points.map(p=>[Number(p[0]),Number(p[1])]);
  }
  let imagePx=null;
  if(Array.isArray(data.image_px_4)&&data.image_px_4.length===4&&data.image_px_4.every(p=>Array.isArray(p)&&p.length===2&&Number.isFinite(Number(p[0]))&&Number.isFinite(Number(p[1])))){
    imagePx=data.image_px_4.map(p=>[Number(p[0]),Number(p[1])]);
  }
  return {ok:true,template:{schema:data.schema,site_name:String(data.site_name||'未命名断面'),shape,pose_mode:poseMode,width_m:Number(data.width_m)||null,height_m:Number(data.height_m)||null,world_points:worldPoints,image_px_4:imagePx,analysis_size:data.analysis_size||null}};
}
function applyTemplateToForm(tpl){
  loadedGcpTemplate=tpl;
  $('calMode').value='gcp4';
  $('poseMode').value=tpl.pose_mode;
  $('gcpShape').value=tpl.shape;
  if(tpl.shape==='rect'){
    $('gcpWidth').value=String(tpl.width_m);
    $('gcpLength').value=String(tpl.height_m);
  }else{
    $('gcpWorldJson').value=JSON.stringify(tpl.world_points);
  }
  $('gcpConfirmed').checked=false;
  syncCalibrationDialog();
  updateTemplateUi();
  if($('gcpTemplateStatus'))$('gcpTemplateStatus').textContent='已导入站点“'+tpl.site_name+'”，请重新勾选共面确认'+(tpl.image_px_4?'（可直接套用像素点或重新选点）':'');
}
function applyLoadedTemplatePoints(){
  if(!loadedGcpTemplate?.image_px_4||!waterAnchor){alert('请先确认水域与站点模板。');return;}
  if(!$('gcpConfirmed').checked){alert('套用站点模板前仍须先勾选“同水面共面与无变焦确认”。');return;}
  const tpl=loadedGcpTemplate;
  const pts=tpl.image_px_4.map(([x,y])=>({x,y}));
  const controls=tpl.shape==='rect'?rectGcpControls(pts,tpl.width_m,tpl.height_m):pts.map((p,i)=>({image_px:[p.x,p.y],world_m:tpl.world_points[i]}));
  const cal=applyGcpCalibration(controls,{poseMode:tpl.pose_mode,sourceMode:tpl.shape,width_m:tpl.width_m,height_m:tpl.height_m,anchorTransform:waterAnchor.transform});
  if(!cal.ok){alert('模板四点标定校验未通过：'+cal.reason);return;}
  $('panel').close?.();
  clearResult('已套用站点模板“'+tpl.site_name+'”四点 GCP');paintPolygon();paintBankPoints();paintGcpQuad();
}
function exportCurrentGcpTemplate(){
  const shape=$('gcpShape').value||'rect',poseMode=$('poseMode').value||'compensated';
  const payload={schema:'flow_vis_gcp4_site_v1',exported_at:new Date().toISOString(),site_name:($('source').textContent||'river_site'),shape,pose_mode:poseMode};
  if(shape==='rect'){
    payload.width_m=Number($('gcpWidth').value);
    payload.height_m=Number($('gcpLength').value);
    payload.world_points=[[0,0],[payload.width_m,0],[payload.width_m,payload.height_m],[0,payload.height_m]];
  }else{
    try{payload.world_points=JSON.parse($('gcpWorldJson').value);}catch(_){payload.world_points=null;}
  }
  if(calibration?.mode==='gcp4'&&Array.isArray(calibration.controls)){
    payload.image_px_4=calibration.controls.map(c=>c.image_px);
    payload.analysis_size={width:work.width,height:work.height};
  }
  const blob=new Blob([JSON.stringify(payload,null,2)],{type:'application/json'});
  const obj=URL.createObjectURL(blob);const a=document.createElement('a');
  a.href=obj;a.download='gcp-site-template.json';a.click();
  setTimeout(()=>URL.revokeObjectURL(obj),1000);
  if($('gcpTemplateStatus'))$('gcpTemplateStatus').textContent='已导出当前站点 GCP 模板 JSON';
}
if($('exportGcpTemplate'))$('exportGcpTemplate').onclick=exportCurrentGcpTemplate;
if($('applyTemplatePoints'))$('applyTemplatePoints').onclick=applyLoadedTemplatePoints;
if($('gcpTemplateFile'))$('gcpTemplateFile').onchange=async e=>{
  const file=e.target.files?.[0];if(!file)return;
  try{
    const parsed=parseGcpTemplate(await file.text());
    if(!parsed.ok){if($('gcpTemplateStatus'))$('gcpTemplateStatus').textContent=parsed.reason;return;}
    applyTemplateToForm(parsed.template);
  }catch(err){if($('gcpTemplateStatus'))$('gcpTemplateStatus').textContent='读取模板失败：'+err.message;}
  e.target.value='';
};

// ===== 稳态采集状态机与可审计 SHA-256 凭证闭环 =====
function medianSorted(arr){
  if(!arr.length)return null;
  const s=arr.slice().sort((a,b)=>a-b),m=Math.floor(s.length/2);
  return s.length&1?s[m]:0.5*(s[m-1]+s[m]);
}
function deviceTelemetry(samples){
  let info={};
  try{
    const value=JSON.parse(window.AndroidBridge?.getDeviceInfoJson()||'{}');
    if(value&&typeof value==='object'&&!Array.isArray(value))info=value;
  }catch(_){/* Browser telemetry remains available. */}
  return {
    ...info,host_kind:window.AndroidBridge?'android_webview':'browser',
    device_model:info.device_model??null,os_version:info.os_version??null,user_agent:navigator.userAgent||null,
    viewport:{w:window.innerWidth??null,h:window.innerHeight??null},
    video_resolution:{w:video.videoWidth||null,h:video.videoHeight||null},
    analysis_resolution:samples.findLast(s=>s.analysis_resolution)?.analysis_resolution||
      {low_w:work.width||null,low_h:work.height||null,high_w:null,high_h:null},
  };
}
function captureTiming(samples,meta,profile){
  const batches=samples.map(s=>s.processing_ms).filter(Number.isFinite).sort((a,b)=>a-b);
  const ms=value=>Number.isFinite(value)?Math.round(value):null;
  const windowMs=meta.capture_window_ms;
  return {
    flow_profile:profile,calibration_elapsed_ms:ms(meta.calibration_elapsed_ms),
    click_to_first_sample_ms:ms(meta.click_to_first_sample_ms),click_to_receipt_ms:ms(meta.click_to_receipt_ms),
    capture_countdown_ms:ms(meta.capture_countdown_ms),capture_window_ms:ms(windowMs),
    batch_processing_ms_median:ms(medianSorted(batches)),
    batch_processing_ms_p95:ms(batches[Math.ceil(.95*batches.length)-1]),
    effective_sample_count:samples.length,effective_sample_hz:windowMs>0?samples.length*1000/windowMs:null,
  };
}
function buildAuditReceipt(samples,meta={}){
  const list=Array.isArray(samples)?samples:[];
  const cellSpeeds=new Map(),cellPixSpeeds=new Map(),regimeVectors=new Map(),rejectCounts={},allVectors=[];
  const candidates=new Set(),supportedObservations=new Map();
  const minCellSupport=Math.max(2,Math.ceil(.20*list.length));
  const sources={ptv_only:0,piv_only:0,fused:0,bedlock_rescued:0};
  let hasSources=false;
  const gridKey=v=>Number.isInteger(v.row)&&Number.isInteger(v.column)?v.row+','+v.column+':'+v.x_m+','+v.y_m:v.x+','+v.y;
  let calibratedCount=0,poseOkCount=0,eligibleSum=0,rmsSum=0,rmsCount=0,glareSum=0,bedSum=0,peakEligible=0;
  for(const s of list){
    const frameCells=new Set();
    if(s.source_breakdown){
      hasSources=true;
      for(const k of Object.keys(sources)) sources[k]+=s.source_breakdown[k]||0;
    }
    if(s.calibrated)calibratedCount++;
    if(s.pose_gate?.ok)poseOkCount++;
    eligibleSum+=s.eligible||0;
    peakEligible=Math.max(peakEligible,s.eligible||0);
    if(Number.isFinite(s.motion?.rms)){rmsSum+=s.motion.rms;rmsCount++;}
    glareSum+=s.glare?.glare_ratio||0;
    bedSum+=s.bedlock_ratio||0;
    for(const r of (s.rejected||[])){
      rejectCounts[r.reason]=(rejectCounts[r.reason]||0)+1;
      if(Number.isFinite(r.x)&&Number.isFinite(r.y))candidates.add(gridKey(r));
    }
    for(const v of (s.vectors||[])){
      const key=gridKey(v);
      candidates.add(key);
      if(v.metric_valid!==false&&Number.isFinite(v.speed)){
        if(!cellSpeeds.has(key))cellSpeeds.set(key,[]);
        cellSpeeds.get(key).push(v.speed);
        if(s.calibrated&&s.pose_gate?.ok&&!frameCells.has(key)){
          frameCells.add(key);
          if(!supportedObservations.has(key))supportedObservations.set(key,[]);
          supportedObservations.get(key).push(v);
        }
      }
      if(Number.isFinite(v.pixel_speed)){
        if(!cellPixSpeeds.has(key))cellPixSpeeds.set(key,[]);
        cellPixSpeeds.get(key).push(v.pixel_speed);
      }
      if([v.vx,v.vy,v.x_m,v.y_m].every(Number.isFinite)){
        if(!regimeVectors.has(key))regimeVectors.set(key,[]);
        regimeVectors.get(key).push(v);
      }
      allVectors.push(v);
    }
  }
  const n=list.length;
  const perCellMetric=[...cellSpeeds.values()].map(medianSorted).filter(Number.isFinite);
  const perCellPix=[...cellPixSpeeds.values()].map(medianSorted).filter(Number.isFinite);
  const avgEligible=n?eligibleSum/n:0;
  const supported=[...supportedObservations.values()].filter(values=>values.length>=minCellSupport);
  const supportedCells=supported.map(values=>medianSorted(values.map(v=>v.speed)));
  const supportedVectors=supported.map(values=>({
    ...values.at(-1),
    vx:medianSorted(values.map(v=>v.vx).filter(Number.isFinite)),
    vy:medianSorted(values.map(v=>v.vy).filter(Number.isFinite)),
  }));
  const aggregatedCoverage=Math.min(1,supportedCells.length/Math.max(Math.round(avgEligible),1));
  const meanCoverage=n?list.reduce((a,s)=>a+(s.coverage||0),0)/n:0;
  const posePassRatio=n?poseOkCount/n:0;
  const meanRms=rmsCount?rmsSum/rmsCount:null;
  const meanGlare=n?glareSum/n:0;
  const meanBedlock=n?bedSum/n:0;
  const calibratedMajority=n>0&&calibratedCount>=Math.ceil(n*0.7);
  const meanCoveragePass=meanCoverage>=0.40&&supportedCells.length>=3&&aggregatedCoverage>=0.40;
  const aggregatedCoveragePass=n>=4&&supportedCells.length>=4&&aggregatedCoverage>=0.40;
  const poseLimitExceeded=list.some(s=>['CAL_CONFIGURATION_CHANGED','CAMERA_MOVED'].includes(s.pose_gate?.reason));
  const candidateSpeed=medianSorted(supportedCells);
  const directionConsistency=ptvDirectionalConsistency(supportedVectors);
  const possibleLock=candidateSpeed>NEAR_ZERO_THRESHOLD_M_S&&meanBedlock>=.70&&directionConsistency<.50;
  const metricTrusted=!possibleLock&&calibratedMajority&&!poseLimitExceeded&&posePassRatio>=0.70&&(meanCoveragePass||aggregatedCoveragePass);
  let verdict='PASS_PREVIEW_UNSCALED',withholdReason=null;
  if(calibratedMajority||poseLimitExceeded){
    if(metricTrusted){verdict='PASS_METRIC';}
    else{
      verdict='WITHHELD_REJECTED';
      const reasons=[];
      if(possibleLock)reasons.push('表面纹理不足或疑似锁底，请开启浅水去底或补充示踪物');
      if(poseLimitExceeded)reasons.push('变焦或机位变化超限');
      if(!meanCoveragePass&&!aggregatedCoveragePass)reasons.push('覆盖或格点支撑不足');
      if(posePassRatio<0.70)reasons.push('岸基稳像通过率不足 70% ('+Math.round(posePassRatio*100)+'%)');
      withholdReason=reasons.join('；')||'质检门控未通过';
    }
  }
  if(meta.usb_accessory?.motion_withheld){
    verdict='WITHHELD_REJECTED';
    withholdReason=EXTERNAL_MOTION_REASON;
  }
  const speedMs=verdict==='PASS_METRIC'?candidateSpeed:null;
  const measurementState=speedMs===null?'UNABLE_TO_MEASURE_WITHHELD':
    speedMs<=NEAR_ZERO_THRESHOLD_M_S?'MEASURED_NEAR_ZERO':'MEASURED_FLOW';
  const metricCounts=countMetricCells(perCellMetric,Math.max(peakEligible,candidates.size));
  const profiles=[...new Set(list.map(s=>s.flow_profile).filter(Boolean))];
  const profile=profiles.length>1?null:profiles[0]||meta.flow_profile||activeFlowProfile()||'baseline';
  const pixMed=!meta.usb_accessory?.motion_withheld&&perCellPix.length&&meanCoverage>=0.40?medianSorted(perCellPix):null;
  const dirDeg=!meta.usb_accessory?.motion_withheld&&meanCoverage>=0.40?dominantDirection(allVectors,verdict==='PASS_METRIC'):null;
  const depth=meta.water_depth_m!==undefined?meta.water_depth_m:list.at(-1)?.flow_regime?.water_depth_m;
  const speedRounded=speedMs===null?null:Number(speedMs.toFixed(4));
  const aggregate=(meta.usb_accessory?.motion_withheld?[]:[...regimeVectors.values()]).map(values=>({
    ...values.at(-1),vx:medianSorted(values.map(v=>v.vx)),vy:medianSorted(values.map(v=>v.vy)),
  }));
  const flowRegime=analyzeFlowRegime(aggregate,{
    waterDepthM:depth,speedMS:speedMs,spacingM:list.findLast(s=>s.ortho_grid)?.ortho_grid?.spacing_m??null,
  });
  const turbulenceValues=list.map(s=>s.flow_regime?.turbulence_intensity).filter(Number.isFinite);
  flowRegime.turbulence_intensity=meta.usb_accessory?.motion_withheld?null:medianSorted(turbulenceValues);
  if(flowRegime.dominant_regime==='mainstream'&&flowRegime.turbulence_intensity>=.2)flowRegime.label='强紊动主流';
  const payload={
    schema:'flow_vis_audit_receipt_v1',
    receipt_id:(meta.id||Array.from({length:8},()=>Math.floor(Math.random()*16).toString(16)).join('')),
    created_at:meta.created_at||new Date().toISOString(),
    source:meta.source||'未知视频源',
    algorithm_version:'0.9',
    verdict,
    measurement_state:measurementState,
    flow_profile:profile,
    ...(profiles.length>1?{flow_profiles:profiles}:{}),
    device_telemetry:deviceTelemetry(list),
    ...(meta.usb_accessory?{usb_accessory:meta.usb_accessory}:{}),
    ...(hasSources?{source_breakdown:sources}:{}),
    timing_summary:captureTiming(list,meta,profile),
    scale_checks:meta.scale_checks||[],
    withhold_reason:withholdReason,
    frames_sampled:n,
    calibration_mode:meta.calibration_mode||(calibratedMajority?'gcp4':null),
    pose_mode:meta.pose_mode||null,
    preprocess_mode:meta.preprocess_mode||(list.at(-1)?.preprocess_mode||'raw'),
    summary:{
      ...metricCounts,
      speed_m_s:speedRounded,
      pixel_speed_px_s:pixMed===null?null:Number(pixMed.toFixed(2)),
      direction_deg:dirDeg===null?null:Number(dirDeg.toFixed(1)),
      coverage_ratio:Number(meanCoverage.toFixed(4)),
      mean_frame_coverage_ratio:Number(meanCoverage.toFixed(4)),
      aggregated_coverage_ratio:Number(aggregatedCoverage.toFixed(4)),
      supported_cells:supportedCells.length,
      min_cell_support:minCellSupport,
      valid_cells:calibratedMajority?perCellMetric.length:perCellPix.length,
      eligible_cells_avg:Math.round(avgEligible),
      pose_pass_ratio:Number(posePassRatio.toFixed(4)),
      pose_rms_px:meanRms===null?null:Number(meanRms.toFixed(3)),
      glare_ratio:Number(meanGlare.toFixed(4)),
      bedlock_ratio:Number(meanBedlock.toFixed(4)),
      direction_consistency:Number(directionConsistency.toFixed(4)),
    },
    rejection_counts:rejectCounts,
    flow_regime:flowRegime,
  };
  return payload;
}
function embedPngReceipt(dataUrl,receipt){
  const prefix='data:image/png;base64,';
  if(!dataUrl?.startsWith(prefix))return null;
  const png=Uint8Array.from(atob(dataUrl.slice(prefix.length)),ch=>ch.charCodeAt(0));
  const end=png.length-12;
  if(end<8||String.fromCharCode(...png.subarray(end+4,end+8))!=='IEND')return null;
  // iTXt uses a Latin-1 keyword and stores the JSON as uncompressed UTF-8.
  const encoder=new TextEncoder(),keyword=encoder.encode('FLOW-VIS audit receipt');
  const bytes=encoder.encode(JSON.stringify(receipt));
  const chunk=new Uint8Array(keyword.length+5+bytes.length+12),view=new DataView(chunk.buffer);
  view.setUint32(0,chunk.length-12);
  chunk.set(encoder.encode('iTXt'),4);
  chunk.set(keyword,8);
  chunk.set(bytes,8+keyword.length+5);
  let crc=0xffffffff;
  for(const byte of chunk.subarray(4,-4)){
    crc^=byte;
    for(let bit=0;bit<8;bit++)crc=(crc>>>1)^(crc&1?0xedb88320:0);
  }
  view.setUint32(chunk.length-4,crc^0xffffffff);
  const out=new Uint8Array(png.length+chunk.length);
  out.set(png.subarray(0,end));out.set(chunk,end);out.set(png.subarray(end),end+chunk.length);
  let binary='';
  for(let i=0;i<out.length;i+=16384)binary+=String.fromCharCode(...out.subarray(i,i+16384));
  return prefix+btoa(binary);
}
function renderReceiptComposite(receipt,encode=true,composite=null){
  try{
    const w=composite?.w||video.videoWidth||canvas.width||844,h=composite?.h||video.videoHeight||canvas.height||480;
    const regime=receipt.flow_regime,hasRegime=!!regime?.dominant_regime;
    const footer=hasRegime?180:162,c=composite?.c||document.createElement('canvas');
    if(!c.getContext)return null;
    if(!composite){c.width=w;c.height=h+footer;}
    const g=c.getContext('2d');if(!g||typeof g.drawImage!=='function')return null;
    if(!composite){
      g.fillStyle='#080c12';g.fillRect(0,0,c.width,c.height);
      if(video.readyState>=2)g.drawImage(video,0,0,w,h);
      g.drawImage(canvas,0,0,w,h);
    }
    if(!encode)return {c,w,h};
    g.fillStyle='rgba(9,13,20,.94)';g.fillRect(0,h,w,footer);
    g.strokeStyle='rgba(110,243,207,.55)';g.lineWidth=1.5;g.beginPath();g.moveTo(0,h);g.lineTo(w,h);g.stroke();
    const s=receipt.summary,spd=s.speed_m_s!==null?s.speed_m_s.toFixed(2)+' m/s':(receipt.verdict==='WITHHELD_REJECTED'?'质检撤数 (null)':(s.pixel_speed_px_s!==null?s.pixel_speed_px_s.toFixed(1)+' px/s':'—'));
    const margin=Math.min(14,w*.04),maxWidth=w-2*margin;
    g.fillStyle='#ffffff';g.font='600 '+Math.min(18,Math.max(13,Math.round(w*.017)))+'px sans-serif';
    g.fillText('FLOW-VIS v0.9 · '+spd+' · 覆盖 '+Math.round(s.coverage_ratio*100)+'%',margin,h+22,maxWidth);
    g.font='12px sans-serif';
    g.fillText('稳像 RMS '+(s.pose_rms_px!==null?s.pose_rms_px.toFixed(2)+' px':'—')+' · 过曝 '+(s.glare_ratio*100).toFixed(1)+'% · '+(receipt.preprocess_mode==='temporal_median'?'浅水去底':'原始灰度'),margin,h+40,maxWidth);
    g.fillText(metricCountText(s),margin,h+58,maxWidth);
    const labels=timingLabels(receipt.timing_summary);
    for(let i=0;i<labels.length;i++)g.fillText(labels[i],margin,h+76+16*i,maxWidth);
    g.fillText(deviceLabel(receipt.device_telemetry),margin,h+127,maxWidth);
    g.fillStyle='#7cf5d4';g.font='12px monospace';
    g.fillText('SHA-256 '+(receipt.sha256||'').slice(0,24)+'…',margin,h+146,maxWidth);
    if(hasRegime)g.fillText([regime.label,hydraulicLabel(regime),regimeIndicesLabel(regime)].filter(Boolean).join(' · '),margin,h+164,maxWidth);
    return embedPngReceipt(c.toDataURL?.('image/png'),receipt);
  }catch(_){return null;}
}
function timingLabels(t={}){
  const elapsed=v=>Number.isFinite(v)?(v/1000).toFixed(2)+' s':'—';
  const batch=v=>Number.isFinite(v)?v+' ms':'—';
  return [
    '标定 '+elapsed(t.calibration_elapsed_ms)+' · 点击到首样本 '+elapsed(t.click_to_first_sample_ms),
    '点击到出凭证 '+elapsed(t.click_to_receipt_ms)+' · 有效采样率 '+(Number.isFinite(t.effective_sample_hz)?t.effective_sample_hz.toFixed(2)+' Hz':'—'),
    '单批处理 中位 '+batch(t.batch_processing_ms_median)+' / P95 '+batch(t.batch_processing_ms_p95),
  ];
}
function metricCountText(s){
  return '近零速 '+s.valid_near_zero_cells+' · 非零速 '+s.valid_nonzero_cells+' · 撤数／拒测 '+s.withheld_or_rejected_cells;
}
function deviceLabel(d={}){
  const a=d.analysis_resolution,b=d.video_resolution,v=d.viewport;
  const size=z=>z?.w&&z?.h?z.w+'×'+z.h:'—';
  return [d.device_model||d.host_kind,d.os_version,'视口 '+size(v),'视频 '+size(b),'分析 '+size({w:a?.low_w,h:a?.low_h})+'／'+size({w:a?.high_w,h:a?.high_h})].filter(Boolean).join(' · ');
}
function openReceiptModal(receipt,pngUrl,clickedAt){
  // Capture the composite from the current frame before displaying the receipt.
  // The last PNG step embeds the signed, finalized receipt without resampling video.
  const deferred=Number.isFinite(clickedAt);
  const composite=deferred?renderReceiptComposite(receipt,false):null;
  const s=receipt.summary,vb=$('receiptVerdict');
  if(vb){
    vb.textContent=receipt.measurement_state==='MEASURED_NEAR_ZERO'?'测得近零速':
      receipt.verdict==='PASS_METRIC'?'定量有效':(receipt.verdict==='WITHHELD_REJECTED'?'质检撤数':'预览尺度');
    if(vb.dataset)vb.dataset.verdict=receipt.verdict==='PASS_METRIC'?'metric':(receipt.verdict==='WITHHELD_REJECTED'?'withheld':'preview');
  }
  if($('receiptSpeedLabel'))$('receiptSpeedLabel').textContent=receipt.verdict==='WITHHELD_REJECTED'?'质检撤数 · 拒绝虚报流速':(receipt.verdict==='PASS_METRIC'?'稳态中位表面流速':'未标定图像速度 (预览)');
  if($('receiptSpeed'))$('receiptSpeed').innerHTML=s.speed_m_s!==null?s.speed_m_s.toFixed(2)+' <small>m/s</small>':(receipt.verdict==='WITHHELD_REJECTED'?'— <small>撤数</small>':(s.pixel_speed_px_s!==null?s.pixel_speed_px_s.toFixed(1)+' <small>px/s</small>':'— <small>m/s</small>'));
  $('receiptSub').textContent=(receipt.withhold_reason||(receipt.frames_sampled+' 帧稳态聚合 · '+(receipt.preprocess_mode==='temporal_median'?'浅水去底':'原始灰度')))+' · '+metricCountText(s)+' · 单帧平均 '+Math.round(s.mean_frame_coverage_ratio*100)+'% / 稳态聚合 '+Math.round(s.aggregated_coverage_ratio*100)+'%';
  if($('receiptDirection'))$('receiptDirection').textContent=s.direction_deg!==null?compassAngle(s.direction_deg):'—';
  if($('receiptCoverage'))$('receiptCoverage').textContent=Math.round(s.coverage_ratio*100)+'%';
  if($('receiptRms'))$('receiptRms').textContent=s.pose_rms_px!==null?s.pose_rms_px.toFixed(2)+' px':'—';
  if($('receiptGlare'))$('receiptGlare').textContent=(s.glare_ratio*100).toFixed(1)+'%';
  if($('receiptMeta'))$('receiptMeta').textContent='来源：'+receipt.source+' · 有效点 '+s.valid_cells+'/'+s.eligible_cells_avg+' · 稳像通过 '+Math.round(s.pose_pass_ratio*100)+'%';
  $('receiptDevice').textContent=deviceLabel(receipt.device_telemetry);
  $('receiptScaleChecks').textContent=(receipt.scale_checks||[]).map(scaleCheckText).join(' · ');
  const regime=receipt.flow_regime;
  $('receiptRegime').hidden=!regime?.dominant_regime;
  if(!$('receiptRegime').hidden){
    $('receiptRegimeLabel').textContent=[regime.label,hydraulicLabel(regime)].filter(Boolean).join(' · ');
    $('receiptRegimeDetail').textContent=regimeFractionsLabel(regime)+' · '+regimeIndicesLabel(regime);
  }
  const rej=$('receiptRejections');
  if(rej){
    rej.replaceChildren();
    const names={weak_texture:'弱纹理',low_correlation:'低相关/反光',ambiguous_peak:'多峰歧义',search_limit:'超搜索窗',forward_backward:'正反不一致',temporal_disagreement:'多帧冲突',single_pair_low_confidence:'单对低置信',boundary:'越界',NMT_OUTLIER:'NMT 邻域离群'};
    const entries=Object.entries(receipt.rejection_counts||{}).sort((a,b)=>b[1]-a[1]).slice(0,5);
    if(!entries.length){const sp=document.createElement('span');sp.className='rej-chip';sp.textContent='无显著拒测项';rej.append(sp);}
    else for(const [k,v] of entries){const sp=document.createElement('span');sp.className='rej-chip';sp.textContent=(names[k]||k)+' ×'+v;rej.append(sp);}
  }
  // Issue the JSON receipt once its payload and visual fields are ready.
  // PNG encoding and actual saving are export operations.
  if(deferred)receipt.timing_summary.click_to_receipt_ms=Math.round(performance.now()-clickedAt);
  receipt.sha256=receipt.sha256||sha256SyncHex(JSON.stringify(receipt));
  const imgUrl=deferred?null:(pngUrl&&embedPngReceipt(pngUrl,receipt))||renderReceiptComposite(receipt);
  lastReceipt={receipt,pngUrl:imgUrl};
  $('receiptExportStatus').textContent='';
  $('shareReceiptFile').hidden=true;
  $('receiptHash').textContent=receipt.sha256;
  $('receiptTiming').replaceChildren(...timingLabels(receipt.timing_summary).map(label=>{
    const item=document.createElement('span');item.textContent=label;return item;
  }));
  if(imgUrl)$('receiptPreview').src=imgUrl;
  $('receiptPreview').hidden=!imgUrl;
  updateStepPill();
  $('receiptModal')?.showModal?.();
  if(deferred&&composite){
    const pending=lastReceipt;
    $('exportReceiptPng').disabled=true;
    setTimeout(()=>{
      if(lastReceipt!==pending)return;
      pending.pngUrl=renderReceiptComposite(receipt,true,composite);
      $('exportReceiptPng').disabled=!pending.pngUrl;
      if(pending.pngUrl){$('receiptPreview').src=pending.pngUrl;$('receiptPreview').hidden=false;}
    },0);
  }else{
    $('exportReceiptPng').disabled=!imgUrl;
  }
}
function updateShutterUi(phase,fraction,text){
  const btn=$('captureBtn'),ring=$('captureRing'),lbl=$('captureLabel'),pill=$('captureStatusPill');
  if(btn?.dataset)btn.dataset.phase=phase;
  if(ring?.style)ring.style.strokeDashoffset=(94.25*(1-Math.max(0,Math.min(1,fraction)))).toFixed(2);
  if(lbl)lbl.textContent=phase==='countdown'?'等待':(phase==='sampling'?'采集中':'采集');
  if(pill){pill.hidden=phase==='idle';if($('captureStatusText')&&text)$('captureStatusText').textContent=text;}
  if(btn)btn.disabled=!waterAnchor||drawing||bankPicking||picking||gcpPicking||phase!=='idle';
}
function cancelSteadyCapture(){
  if(captureState.timer){clearTimeout(captureState.timer);captureState.timer=null;}
  if(captureState.ticker){clearInterval(captureState.ticker);captureState.ticker=null;}
  captureState={phase:'idle',timer:null,ticker:null,startedAt:0,samples:[]};
  updateShutterUi('idle',0,'');
  updateStepPill();
}
function observeUsbCameraCadence(meta){
  const now=performance.now(),previousFrame=cameraCadence;
  let intervals=[];
  if(previousFrame&&now-previousFrame.seenAt<500){
    const frames=meta.presentedFrames-previousFrame.presentedFrames;
    const interval=1000*(meta.mediaTime-previousFrame.mediaTime)/frames;
    if(frames>0&&interval>=4&&interval<=150)intervals=[...previousFrame.intervals.slice(-7),interval];
  }
  cameraCadence={mediaTime:meta.mediaTime,presentedFrames:meta.presentedFrames,seenAt:now,intervals};
}
function usbMotionActive(){
  return !!(stream&&usbAccessory?.state==='synced'&&usbAccessory.imu?.mapped_host_ns&&
    !usbAccessory.imu.steady&&performance.now()-usbAccessory.polledAt<350);
}
function showUsbMotionWarning(){
  const pairing=previous;
  clearResult(EXTERNAL_MOTION_REASON);
  previous=pairing;
  paintPolygon();paintBankPoints();paintGcpQuad();
  $('hudCard').dataset.state='warn';
  $('mode').textContent='外设晃动';
  $('motionState').textContent='机位晃动 · 暂停读数';
}
function pollUsbAccessory(dispatchShutter=true){
  const now=performance.now(),cadence=cameraCadence;
  const interval=stream&&cadence?.intervals.length>=3&&now-cadence.seenAt<500?medianSorted(cadence.intervals):0;
  let state;
  try{state=JSON.parse(window.AndroidBridge.readUsbAccessoryJson(interval));}
  catch(_){state={state:'usb_error'};}
  const {shutters=[],...snapshot}=state;
  const wasMoving=usbMotionActive();
  usbAccessory={...snapshot,polledAt:now};
  const moving=usbMotionActive(),pill=$('usbAccessoryPill');
  const status={
    not_connected:'未连接',permission_pending:'待授权',permission_denied:'权限未授予',
    opening:'正在连接',sync_pending:'待同步',synced:'已同步',usb_error:'连接异常',
  };
  const pitch=snapshot.imu?.pitch_deg;
  const range=snapshot.range?.distance_mm;
  const detail=['外设'+(status[snapshot.state]||'未连接')];
  if(Number.isFinite(pitch))detail.push('俯仰 '+pitch.toFixed(1)+'° '+(Math.abs(pitch-36.9)<=3?'≈36.9°':'目标 36.9°'));
  if(Number.isFinite(range))detail.push('斜距 '+(range/1000).toFixed(2)+' m');
  if(moving)detail.push('晃动 · 撤数');
  const label=detail.join(' · ');
  if(pill.textContent!==label)pill.textContent=label;
  pill.hidden=false;
  pill.dataset.shake=String(moving);
  if(moving&&!wasMoving&&latest)showUsbMotionWarning();

  const timing=captureState;
  if(stream&&timing.phase==='sampling'){
    const shake=snapshot.last_shake;
    const inWindow=shake?.mapped_host_ns&&shake.received_age_ms<=now-timing.samplingAt;
    if(inWindow||moving)timing.usbMotion=shake?.mapped_host_ns?shake:snapshot.imu;
  }
  if(dispatchShutter&&stream&&activeRun&&!video.paused&&shutters.length&&captureState.phase==='idle'&&
    !drawing&&!bankPicking&&!picking&&!gcpPicking&&!scalePick&&!$('receiptModal')?.open){
    startSteadyCapture({...shutters[0],observed:snapshot});
  }
  return snapshot;
}
async function finalizeSteadyCapture(){
  const finished=performance.now(),timing=captureState;
  const usbEnd=stream&&window.AndroidBridge?.readUsbAccessoryJson?pollUsbAccessory(false):null;
  const usbMetadata=timing.usbStart?.protocol||timing.usbTrigger||usbEnd?.protocol||timing.usbMotion?{
    trigger:timing.usbTrigger||{source:'screen'},
    start:timing.usbStart||null,end:usbEnd,
    motion_withheld:!!timing.usbMotion,motion_observation:timing.usbMotion||null,
    motion_scope:'live_capture_window',
  }:null;
  const samples=captureState.samples.slice();
  if(captureState.timer){clearTimeout(captureState.timer);captureState.timer=null;}
  if(captureState.ticker){clearInterval(captureState.ticker);captureState.ticker=null;}
  captureState={phase:'idle',timer:null,ticker:null,startedAt:0,samples:[]};
  updateShutterUi('idle',0,'');
  const receipt=buildAuditReceipt(samples,{
    source:$('source').textContent,
    calibration_mode:timing.calibrationMode,
    pose_mode:timing.poseMode,
    preprocess_mode:$('shallowDebed')?.checked?'temporal_median':'raw',
    water_depth_m:waterDepth(),
    flow_profile:timing.flowProfile,
    calibration_elapsed_ms:timing.calibrationElapsed,
    scale_checks:timing.scaleChecks,
    usb_accessory:usbMetadata,
    click_to_first_sample_ms:timing.firstSampleAt===undefined?null:timing.firstSampleAt-timing.clickedAt,
    capture_countdown_ms:timing.samplingAt-timing.clickedAt,
    capture_window_ms:finished-timing.samplingAt,
  });
  openReceiptModal(receipt,undefined,timing.clickedAt);
}
function startSteadyCapture(usbTrigger=null){
  if(!waterAnchor||captureState.phase!=='idle')return;
  const hardware=usbTrigger?.observed;
  openDrawer(null);
  captureState={phase:'countdown',timer:null,ticker:null,startedAt:Date.now(),clickedAt:performance.now(),samples:[],
    usbTrigger:hardware?Object.fromEntries(Object.entries(usbTrigger).filter(([key])=>key!=='observed')):null,
    calibrationElapsed:calibration?.calibration_elapsed_ms,scaleChecks:calibration?.scale_checks?.slice()||[],
    calibrationMode:calibration?.mode||(calibration?'pinhole':null),poseMode:calibration?.poseMode||null,
    flowProfile:activeFlowProfile()||'baseline'};
  const beginSampling=()=>{
    captureState.phase='sampling';captureState.startedAt=Date.now();captureState.samplingAt=performance.now();
    captureState.usbStart=hardware||(stream&&window.AndroidBridge?.readUsbAccessoryJson?pollUsbAccessory(false):null);
    if(stream&&usbMotionActive())captureState.usbMotion=usbAccessory.imu;
    if(hardware&&usbTrigger.mapped_host_ns&&usbTrigger.pitch_deg!==null&&!usbTrigger.steady)captureState.usbMotion=captureState.usbTrigger;
    updateShutterUi('sampling',0.2,'稳态采集中 4.0s');
    captureState.timer=setTimeout(finalizeSteadyCapture,CAPTURE_DURATION_MS);
  };
  captureState.ticker=setInterval(()=>{
    const elapsed=Date.now()-captureState.startedAt;
    if(captureState.phase==='countdown'){
      const rem=Math.max(0,(CAPTURE_COUNTDOWN_MS-elapsed)/1000);
      updateShutterUi('countdown',elapsed/CAPTURE_COUNTDOWN_MS*0.2,'防触屏倒计时 '+rem.toFixed(1)+'s · 请松手稳住机位');
    }else if(captureState.phase==='sampling'){
      const rem=Math.max(0,(CAPTURE_DURATION_MS-elapsed)/1000);
      updateShutterUi('sampling',0.2+elapsed/CAPTURE_DURATION_MS*0.8,'稳态采集中 '+rem.toFixed(1)+'s · 已聚合 '+captureState.samples.length+' 帧');
    }
  },100);
  if(hardware)beginSampling();
  else{
    updateShutterUi('countdown',0,'防触屏倒计时 2.0s · 请松手稳住机位');
    captureState.timer=setTimeout(beginSampling,CAPTURE_COUNTDOWN_MS);
  }
}
if($('captureBtn'))$('captureBtn').onclick=startSteadyCapture;
if($('cancelCapture'))$('cancelCapture').onclick=cancelSteadyCapture;
if(window.AndroidBridge?.readUsbAccessoryJson){
  setInterval(()=>{if(document.visibilityState!=='hidden')pollUsbAccessory();},100);
  pollUsbAccessory();
}
function saveNativeEvidence(name,type,base64){
  if(!window.AndroidBridge?.saveEvidenceFile)return false;
  try{
    const result=JSON.parse(window.AndroidBridge.saveEvidenceFile(name,type,base64));
    $('receiptExportStatus').textContent=result.ok?'已保存 '+(result.relativePath||'Downloads/FlowVis')+' · '+(result.filename||name):'保存失败 · '+(result.error||name);
    if(result.ok&&result.uri&&window.AndroidBridge.shareEvidenceFile){
      lastReceipt.savedFile={uri:result.uri,type};
      $('shareReceiptFile').hidden=false;
    }
  }catch(error){$('receiptExportStatus').textContent='保存失败 · '+error.message;}
  return true;
}
function utf8Base64(value){
  const bytes=new TextEncoder().encode(value);
  let binary='';
  for(let i=0;i<bytes.length;i+=16384)binary+=String.fromCharCode(...bytes.subarray(i,i+16384));
  return btoa(binary);
}
if($('exportReceiptJson'))$('exportReceiptJson').onclick=()=>{
  if(!lastReceipt?.receipt)return;
  const name='audit-receipt-'+lastReceipt.receipt.receipt_id+'.json';
  const json=JSON.stringify(lastReceipt.receipt,null,2);
  if(saveNativeEvidence(name,'application/json',utf8Base64(json)))return;
  const blob=new Blob([json],{type:'application/json'});
  const obj=URL.createObjectURL(blob);const a=document.createElement('a');
  a.href=obj;a.download=name;a.click();
  setTimeout(()=>URL.revokeObjectURL(obj),1000);
};
if($('exportReceiptPng'))$('exportReceiptPng').onclick=()=>{
  if(!lastReceipt?.pngUrl)return;
  const name='flow-evidence-'+lastReceipt.receipt.receipt_id+'.png';
  if(saveNativeEvidence(name,'image/png',lastReceipt.pngUrl.slice('data:image/png;base64,'.length)))return;
  const a=document.createElement('a');a.href=lastReceipt.pngUrl;a.download=name;a.click();
};
$('nativeSelfTestBtn').hidden=!window.AndroidBridge?.runNativeGoldenSelfTest;
$('nativeSelfTestBtn').onclick=()=>{
  try{
    const result=JSON.parse(window.AndroidBridge.runNativeGoldenSelfTest());
    $('receiptExportStatus').textContent=result.ok?'原生黄金自检通过 · '+(result.cases?.length??0)+' 组':('原生黄金自检失败 · '+(result.error||JSON.stringify(result.cases||[])));
  }catch(error){$('receiptExportStatus').textContent='原生自检失败 · '+error.message;}
};
function enterNativeMode(){
  if(!window.AndroidBridge?.openNativeMode)return;
  $('receiptModal').close?.();
  $('change').onclick();
  openDrawer(null);
  window.AndroidBridge.openNativeMode();
}
for(const id of ['openNativeModeBtn','nativeModeEntry']){
  $(id).hidden=!window.AndroidBridge?.openNativeMode;
  $(id).onclick=enterNativeMode;
}
$('shareReceiptFile').onclick=()=>{
  const file=lastReceipt?.savedFile;
  if(file)window.AndroidBridge?.shareEvidenceFile(file.uri,file.type);
};
$('record').onclick=()=>downloadDataset('vectors.csv');
$('downloadJson').onclick=()=>downloadDataset('dataset.json');
$('datasetHistory').onchange=updateRecorder;
window.addEventListener('pagehide',stop);
// Opening the app initiates the browser's camera permission flow.
camera();
if(typeof fetch==='function')refreshHistory();
