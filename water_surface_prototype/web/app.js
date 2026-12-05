/* No third-party scripts, models, or online services. */
const $ = id => document.getElementById(id);
const params = new URLSearchParams(location.search);
const token = params.get('token') || sessionStorage.getItem('flowToken') || '';
if (token) sessionStorage.setItem('flowToken', token);
const canvas = $('view'), ctx = canvas.getContext('2d'), decoder = $('decoder');
const state = {payload:null, frame:null, points:[], staticRegion:null, pick:'calibration',
  staticFirst:null, result:null, job:null, videoURL:null, videoName:null, playing:false, busy:false};

function status(text, error=false) { $('statusBox').textContent=text; $('statusBox').classList.toggle('error',error); }
function setBusy(flag){state.busy=flag;document.querySelectorAll('.controls input,.controls button').forEach(e=>e.disabled=flag);$('analyze').disabled=flag||!state.frame;}
async function api(path, options={}) {
  const response = await fetch(path,{...options,headers:{'X-Flow-Token':token,...options.headers}});
  if(!response.ok) { let body; try{body=await response.json();}catch{body={error:`HTTP ${response.status}`};} throw Error(body.error); }
  return response;
}
function resetResult(){ state.result=null; state.job=null; $('speed').innerHTML='—<small>m/s</small>';
  $('coverage').innerHTML='—<small>%</small>'; $('elapsed').innerHTML='—<small>s</small>';
  $('exportJson').disabled=$('exportCsv').disabled=true; $('reasons').replaceChildren();
  $('evidenceText').textContent='计算后保留标定、逐帧时间、算法版本、阈值及失败记录。'; $('technical').textContent='暂无任务';
}
function frameImage(frame,w,h){ const bytes=Uint8Array.from(atob(frame.gray_b64),c=>c.charCodeAt(0));
  if(bytes.length!==w*h) throw Error('帧数据长度错误。');
  const image=new ImageData(w,h); for(let i=0;i<bytes.length;i++){ image.data[i*4]=bytes[i];image.data[i*4+1]=bytes[i];image.data[i*4+2]=bytes[i];image.data[i*4+3]=255; }return image;
}
function paint(index=0){
  if(!state.frame)return;
  const p=state.payload;
  ctx.putImageData(p?.frames?.[index] ? frameImage(p.frames[index],p.width,p.height):state.frame,0,0);
  const pts=state.points;
  if(pts.length){ctx.beginPath();pts.forEach(([x,y],i)=>i?ctx.lineTo(x,y):ctx.moveTo(x,y));if(pts.length===4)ctx.closePath();ctx.strokeStyle='#6ce1b1';ctx.lineWidth=1.3;ctx.stroke();if(pts.length===4){ctx.fillStyle='#6ce1b111';ctx.fill();}}
  pts.forEach(([x,y],i)=>{ctx.beginPath();ctx.arc(x,y,3.5,0,Math.PI*2);ctx.fillStyle='#9cf2cb';ctx.fill();ctx.font='bold 11px sans-serif';ctx.fillText(String(i+1),x+6,y-5);});
  if(state.staticRegion){const [x0,y0,x1,y1]=state.staticRegion;ctx.setLineDash([4,3]);ctx.strokeStyle='#f4bd75';ctx.strokeRect(x0,y0,x1-x0,y1-y0);ctx.setLineDash([]);}
  if(state.staticFirst){ctx.fillStyle='#f4bd75';ctx.fillRect(state.staticFirst[0]-2,state.staticFirst[1]-2,4,4);}
  for(const v of state.result?.vectors||[]){const x=v.x_px,y=v.y_px;if(!v.valid){ctx.fillStyle='#b0bdb8';ctx.fillRect(x-1,y-1,2,2);continue;}
    const dx=v.dx_px*6,dy=v.dy_px*6,ang=Math.atan2(dy,dx);ctx.strokeStyle='#72f3bf';ctx.fillStyle='#72f3bf';ctx.lineWidth=1;
    ctx.beginPath();ctx.moveTo(x,y);ctx.lineTo(x+dx,y+dy);ctx.stroke();ctx.beginPath();ctx.moveTo(x+dx,y+dy);ctx.lineTo(x+dx-4*Math.cos(ang-.5),y+dy-4*Math.sin(ang-.5));ctx.lineTo(x+dx-4*Math.cos(ang+.5),y+dy-4*Math.sin(ang+.5));ctx.closePath();ctx.fill();}
}
function activateSource(label, kind){$('empty').style.display='none';$('sourceLabel').textContent=label;$('dataBadge').textContent=kind==='synthetic'?'合成数据 · 非实测':'真实影像 · 待验证';$('analyze').disabled=false;$('previewFrames').disabled=!state.payload;}
function loadSequence(p,label){ if(p.schema_version!==1||!Array.isArray(p.frames)||!p.frames.length)throw Error('帧序列格式错误。');
  if(!Number.isInteger(p.width)||!Number.isInteger(p.height)||p.width<96||p.width>960||p.height<96||p.height>720||p.frames.length>32)throw Error('帧序列尺寸或帧数超出当前范围（96–960×96–720，4–32帧）。');
  state.payload=p;state.frame=frameImage(p.frames[0],p.width,p.height);state.videoName=null;
  decoder.pause();decoder.removeAttribute('src');decoder.load();
  state.points=p.calibration?.points?.map(x=>[...x])||[];state.staticRegion=p.static_region||null;state.staticFirst=null;
  canvas.width=p.width;canvas.height=p.height;resetResult();
  $('widthM').value=p.calibration?.width_m||2.55;$('heightM').value=p.calibration?.height_m||1.59;
  $('planeConfirmed').checked=p.calibration?.water_plane_confirmed===true;$('fixedConfirmed').checked=p.fixed_camera_confirmed===true;
  state.pick='calibration';$('calibrate').classList.add('selected');$('staticPick').classList.remove('selected');
  $('frameCount').value=p.frames.length;activateSource(label,p.source_kind);paint();$('pickHint').textContent='已载入标定与参照信息；修改后必须重新计算。';
}
async function loadDemo(kind){if(state.busy)return;try{status('正在生成明确标记的合成数据…');const p=await(await api('/api/demo?kind='+kind)).json();
  loadSequence(p,kind==='flat'?'合成弱纹理 · 应当拒测':kind==='shake'?'合成相机平移 · 应当拒测':'合成纹理平移 · 真值0.30 m/s');
  status('合成数据只验证计算流程。点击“开始分析”运行电脑算法端。');
}catch(e){status(e.message,true);}}
document.querySelectorAll('[data-demo]').forEach(b=>b.onclick=()=>loadDemo(b.dataset.demo));

function setPick(mode){if(state.busy)return;resetResult();state.pick=mode;state.staticFirst=null;
  if(mode==='calibration')state.points=[];else state.staticRegion=null;
  $('calibrate').classList.toggle('selected',mode==='calibration');$('staticPick').classList.toggle('selected',mode==='static');
  $('pickHint').textContent=mode==='calibration'?'依次点击已知矩形的左上、右上、右下、左下。':'在静止岸边纹理上点击矩形的两个对角点，框内须有足够纹理。';paint();}
$('calibrate').onclick=()=>setPick('calibration');$('staticPick').onclick=()=>setPick('static');
canvas.addEventListener('pointerdown',e=>{if(!state.frame||state.busy)return;const r=canvas.getBoundingClientRect();
  const p=[Math.max(0,Math.min(canvas.width-1,Math.round((e.clientX-r.left)*canvas.width/r.width))),Math.max(0,Math.min(canvas.height-1,Math.round((e.clientY-r.top)*canvas.height/r.height)))];
  resetResult();if(state.pick==='calibration'){if(state.points.length===4)state.points=[];state.points.push(p);$('pickHint').textContent=`已选${state.points.length}/4点。`;
  }else{if(!state.staticFirst){state.staticFirst=p;$('pickHint').textContent='再点击静止参照矩形的另一对角。';}else{const a=state.staticFirst;state.staticRegion=[Math.min(a[0],p[0]),Math.min(a[1],p[1]),Math.max(a[0],p[0]),Math.max(a[1],p[1])];state.staticFirst=null;$('pickHint').textContent='静止参照已选择。';}}paint();});
for(const id of ['widthM','heightM','planeConfirmed','fixedConfirmed','frameCount','frameInterval'])$(id).addEventListener('change',()=>{if(!state.busy){resetResult();paint();}});

function once(element,event){return new Promise((resolve,reject)=>{const timer=setTimeout(()=>{cleanup();reject(Error('视频读取超时，可能是浏览器不支持该编码。'));},10000);
  const ok=()=>{cleanup();resolve();},bad=()=>{cleanup();reject(Error('浏览器无法解码此视频；请使用可播放的MP4或WebM。'));};
  const cleanup=()=>{clearTimeout(timer);element.removeEventListener(event,ok);element.removeEventListener('error',bad);};element.addEventListener(event,ok,{once:true});element.addEventListener('error',bad,{once:true});});}
$('videoFile').onchange=async e=>{const file=e.target.files[0];if(!file||state.busy)return;try{
  if(state.videoURL)URL.revokeObjectURL(state.videoURL);state.videoURL=URL.createObjectURL(file);const ready=once(decoder,'loadeddata');decoder.src=state.videoURL;await ready;
  if(!Number.isFinite(decoder.duration)||decoder.duration<.3)throw Error('视频长度无效，至少需0.3秒。');
  const scale=Math.min(640/decoder.videoWidth,480/decoder.videoHeight,1);canvas.width=Math.round(decoder.videoWidth*scale);canvas.height=Math.round(decoder.videoHeight*scale);
  if(canvas.width<96||canvas.height<96)throw Error('视频分析尺寸过小，请用横屏正常拍摄。');
  ctx.drawImage(decoder,0,0,canvas.width,canvas.height);state.frame=ctx.getImageData(0,0,canvas.width,canvas.height);state.payload=null;state.videoName=file.name;state.points=[];state.staticRegion=null;state.staticFirst=null;resetResult();$('planeConfirmed').checked=$('fixedConfirmed').checked=false;
  activateSource(`${file.name} · ${decoder.videoWidth}×${decoder.videoHeight} · ${decoder.duration.toFixed(1)}s`,'real_video');
  status('视频已载入。请先选四个标定点和静止参照。原型不把屏幕比例当作已知物理尺度。');paint();
}catch(e){status(e.message,true);}};
$('sequenceFile').onchange=async e=>{const f=e.target.files[0];if(!f||state.busy)return;try{if(f.size>32*1024*1024)throw Error('帧序列文件须小于32MB。');const p=JSON.parse(await f.text());loadSequence(p,f.name);status('序列已导入，时间戳和来源由文件提供；请核对后计算。');}catch(e){status(e.message,true);}};

async function presentedFrameAt(target){
  if(typeof decoder.requestVideoFrameCallback!=='function')throw Error('此浏览器不能提供逐帧呈现时间戳，请换用新版Chrome/Edge，或导入可靠时间戳帧序列。');
  return new Promise((resolve,reject)=>{let cb;const timer=setTimeout(()=>{if(cb)decoder.cancelVideoFrameCallback(cb);reject(Error('未取得视频帧的呈现时间戳，已停止换算。请使用Chrome/Edge或帧序列。'));},8000);
    cb=decoder.requestVideoFrameCallback((_,m)=>{clearTimeout(timer);if(!Number.isFinite(m.mediaTime)){reject(Error('呈现时间戳无效。'));return;}ctx.drawImage(decoder,0,0,canvas.width,canvas.height);const image=ctx.getImageData(0,0,canvas.width,canvas.height);const gray=new Uint8Array(canvas.width*canvas.height);for(let i=0;i<gray.length;i++)gray[i]=Math.round(.299*image.data[i*4]+.587*image.data[i*4+1]+.114*image.data[i*4+2]);let binary='';for(let i=0;i<gray.length;i+=8192)binary+=String.fromCharCode(...gray.subarray(i,i+8192));resolve({t:m.mediaTime,gray_b64:btoa(binary)});});
    decoder.currentTime=target;
  });
}
async function collectVideo(){
  decoder.pause();
  const n=Number($('frameCount').value),interval=Number($('frameInterval').value);
  if(!Number.isInteger(n)||n<4||n>32||!Number.isFinite(interval)||interval<.02||interval>1)throw Error('分析帧数4–32，采样间隔0.02–1秒。');
  const start=.15;if(start+(n-1)*interval>=decoder.duration-.03)throw Error('当前视频太短，请减少帧数或采样间隔。');
  const frames=[];for(let i=0;i<n;i++){status(`正在读取分析帧 ${i+1}/${n}，保留实际呈现时间戳…`);const f=await presentedFrameAt(start+i*interval);if(frames.length&&f.t<=frames.at(-1).t)throw Error('采到了重复或非递增时间戳，请增加采样间隔。');frames.push(f);}
  return {schema_version:1,width:canvas.width,height:canvas.height,frames,source_kind:'real_video',timing_source:'video_presentation_timestamps',source_name:state.videoName,source_width:decoder.videoWidth,source_height:decoder.videoHeight,sampling_requested_interval_s:interval,browser_decoder:navigator.userAgent,resize_method:'browser_canvas_default'};
}
function renderResult(r){state.result=r;const s=r.summary,passed=r.status!=='rejected';
  $('speed').innerHTML=(s.median_speed_m_s===null?'—':s.median_speed_m_s.toFixed(3))+'<small>m/s</small>';
  $('coverage').innerHTML=(100*s.valid_grid_coverage).toFixed(0)+'<small>%</small>';$('elapsed').innerHTML=s.elapsed_s.toFixed(2)+'<small>s</small>';
  $('evidenceText').textContent=`${r.frames}帧 · ${s.valid_cells}/${s.eligible_grid_cells}个网格有效 · ${r.source_kind==='synthetic'?'合成数据，不代表真实河流':'实视频探索结果，需独立参考测量'}`;
  $('reasons').replaceChildren();const labels={low_texture:'低纹理',poor_match:'匹配不足',ambiguous_peak:'峰值不唯一',search_limit:'超出位移搜索范围',forward_backward:'正反匹配不一致',camera_motion:'静止参照发生移动',static_reference_unreliable:'静止参照不可靠',edge:'靠近图像边界'};
  for(const [name,count]of Object.entries(r.rejection_counts)){const span=document.createElement('span');span.className='reason';span.textContent=`${labels[name]||name}：${count}`;$('reasons').append(span);}
  $('warnings').replaceChildren();for(const text of r.warnings){const li=document.createElement('li');li.textContent=text;$('warnings').append(li);}
  $('technical').textContent=JSON.stringify({session_id:r.session_id,engine:r.engine,algorithm_version:r.algorithm_version,timing_source:r.timing_source,thresholds:r.thresholds,calibration:r.calibration,timestamps_s:r.timestamps_s,input_sha256:r.input_sha256},null,2);
  $('exportJson').disabled=$('exportCsv').disabled=false;
  status(passed?(r.source_kind==='synthetic'?'合成基线已完成：计算流程通过，不等于实水精度验证。':'分析完成：结果仅为探索性表面速度，请用独立参考数据核验。'):'本次拒测：有效网格不足，未给出整体速度。请检查参照区、纹理和位移。',!passed);paint();
}
$('analyze').onclick=async()=>{if(state.busy)return;try{
  if(state.points.length!==4)throw Error('请先选择四个标定点。');if(!state.staticRegion)throw Error('请先选择静止参照矩形。');if(!$('planeConfirmed').checked||!$('fixedConfirmed').checked)throw Error('请确认平面条件和固定机位。');
  setBusy(true);resetResult();const p=state.videoName?await collectVideo():structuredClone(state.payload);if(!p)throw Error('请先载入数据。');
  p.calibration={points:state.points.map(p=>[...p]),width_m:Number($('widthM').value),height_m:Number($('heightM').value),water_plane_confirmed:true};p.fixed_camera_confirmed=true;p.static_region=[...state.staticRegion];
  state.payload=p;state.frame=frameImage(p.frames[0],p.width,p.height);$('previewFrames').disabled=false;paint();status('分析任务已提交电脑端…');
  const submitted=await(await api('/api/jobs',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(p)})).json();state.job=submitted.id;
  while(true){await new Promise(r=>setTimeout(r,700));const job=await(await api('/api/jobs/'+state.job)).json();if(job.status==='done'){renderResult(job.result);break;}if(job.status==='failed')throw Error(job.error);status(`电脑端${job.status==='queued'?'排队':'计算中'} · ${Math.round(job.progress*100)}%`);}
}catch(e){status(e.message,true);}finally{setBusy(false);}};
$('previewFrames').onclick=async()=>{if(!state.payload||state.playing||state.busy)return;state.playing=true;try{for(let i=0;i<state.payload.frames.length;i++){paint(i);await new Promise(r=>setTimeout(r,120));}}finally{state.playing=false;paint();}};
async function download(kind){try{if(!state.job)return;const response=await api(`/api/jobs/${state.job}/${kind}`);const url=URL.createObjectURL(await response.blob());const a=document.createElement('a');a.href=url;a.download=kind;a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);}catch(e){status(e.message,true);}}
$('exportJson').onclick=()=>download('result.json');$('exportCsv').onclick=()=>download('vectors.csv');
api('/api/health').then(()=>{$('connection').textContent='已连接 · 电脑本地计算';}).catch(e=>{$('connection').textContent='连接失败';status(e.message,true);});
