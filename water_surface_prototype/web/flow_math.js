'use strict';
const step = 22, radius = 7, search = 8;
const ROBUST_FLOW_PROFILE = 'ncc_robust_v2';

function refineCorrelationPeak2d(at, x, y, center) {
  const left=at(x-1,y),right=at(x+1,y),top=at(x,y-1),bottom=at(x,y+1);
  const xx=left-2*center+right,yy=top-2*center+bottom;
  const xy=(at(x+1,y+1)-at(x-1,y+1)-at(x+1,y-1)+at(x-1,y-1))*.25;
  const determinant=xx*yy-xy*xy;
  if(xx>=-.01||yy>=-.01||determinant<=1e-8)return null;
  const gx=(right-left)*.5,gy=(bottom-top)*.5;
  const sx=(xy*gy-yy*gx)/determinant,sy=(xy*gx-xx*gy)/determinant;
  return Math.abs(sx)<=.5&&Math.abs(sy)<=.5?{sx,sy}:null;
}

function match(a,b,x,y,w,h,targetX=x,targetY=y,robust=false) {
  const margin=radius+search;
  const cx=Math.round(targetX),cy=Math.round(targetY);
  if(x<radius||y<radius||x>=w-radius||y>=h-radius||cx<margin||cy<margin||cx>=w-margin||cy>=h-margin)return null;
  const template=[];let sum=0,square=0;
  for(let j=-radius;j<=radius;j+=2)for(let i=-radius;i<=radius;i+=2){
    const v=a[(y+j)*w+x+i];template.push(v);sum+=v;square+=v*v;
  }
  const n=template.length, variance=square-sum*sum/n;
  if(variance/n<36)return null;
  const scores=new Float32Array((2*search+1)**2);let bestScore=-2,bestX=0,bestY=0;
  for(let dy=-search;dy<=search;dy++)for(let dx=-search;dx<=search;dx++){
    let s=0,q=0,c=0,k=0;
    for(let j=-radius;j<=radius;j+=2)for(let i=-radius;i<=radius;i+=2){
      const v=b[(cy+j+dy)*w+cx+i+dx];s+=v;q+=v*v;c+=template[k++]*v;
    }
    const denom=Math.sqrt(variance*(q-s*s/n));
    const score=denom>0?(c-sum*s/n)/denom:-2;
    scores[(dy+search)*(2*search+1)+dx+search]=score;
    if(score>bestScore){bestScore=score;bestX=dx;bestY=dy;}
  }
  let second=-2;
  for(let dy=-search;dy<=search;dy++)for(let dx=-search;dx<=search;dx++){
    if(Math.abs(dx-bestX)>1||Math.abs(dy-bestY)>1)second=Math.max(second,scores[(dy+search)*(2*search+1)+dx+search]);
  }
  if(bestScore<.72||bestScore-second<.04||Math.abs(bestX)===search||Math.abs(bestY)===search)return null;
  const at=(dx,dy)=>scores[(dy+search)*(2*search+1)+dx+search];
  function subpixel(minus,plus){
    const curvature=minus-2*bestScore+plus;
    return bestScore>=.9995||curvature>=-.01?0:Math.max(-.5,Math.min(.5,.5*(minus-plus)/curvature));
  }
  const coupled=robust&&bestScore<.9995?refineCorrelationPeak2d(at,bestX,bestY,bestScore):null;
  return {dx:cx+bestX-x,dy:cy+bestY-y,score:bestScore,
    subX:coupled?.sx??subpixel(at(bestX-1,bestY),at(bestX+1,bestY)),subY:coupled?.sy??subpixel(at(bestX,bestY-1),at(bestX,bestY+1))};
}
function track(a,b,x,y,w,h,targetX=x,targetY=y,robust=false){
  const m=match(a,b,x,y,w,h,targetX,targetY,robust);if(!m)return null;
  const back=match(b,a,x+m.dx,y+m.dy,w,h,x,y,robust);
  return back&&Math.hypot(m.dx+back.dx,m.dy+back.dy)<=1.5?m:null;
}
const CAL_RELATIVE_EDGE = 0.01;
const CAL_MIN_CORNER_SINE = 0.02;
const CAL_MIN_PIVOT = 1e-5;
const CAL_MIN_DENOM = 1e-3;
const CAL_MAX_SCALE_RATIO = 25;
const POSE_ZOOM_LIMIT = 0.01;
const POSE_ANGLE_LIMIT_DEG = 0.5;
const POSE_FIXED_SHIFT_PX = 0.75;
const POSE_COMPENSATED_SHIFT_PX = 12;

function toPair(p){
  return Array.isArray(p)?[Number(p[0]),Number(p[1])]:[Number(p?.x),Number(p?.y)];
}
function normalizeQuad(quad){
  let cx=0,cy=0;
  for(const [x,y] of quad){if(!Number.isFinite(x)||!Number.isFinite(y))return null;cx+=x/4;cy+=y/4;}
  let scale=0;
  for(const [x,y] of quad)scale=Math.max(scale,Math.hypot(x-cx,y-cy));
  if(!Number.isFinite(scale)||scale<=0)return null;
  return {center:[cx,cy],scale,points:quad.map(([x,y])=>[(x-cx)/scale,(y-cy)/scale])};
}
function wellShapedQuad(points){
  let positive=false,negative=false;
  for(let i=0;i<4;i++){
    const p0=points[i],p1=points[(i+1)%4],p2=points[(i+2)%4];
    const ax=p1[0]-p0[0],ay=p1[1]-p0[1],bx=p2[0]-p1[0],by=p2[1]-p1[1];
    const la=Math.hypot(ax,ay),lb=Math.hypot(bx,by);
    if(Math.min(la,lb)<CAL_RELATIVE_EDGE)return false;
    const sine=(ax*by-ay*bx)/(la*lb);
    if(Math.abs(sine)<CAL_MIN_CORNER_SINE)return false;
    if(sine>0)positive=true;
    if(sine<0)negative=true;
  }
  return !(positive&&negative);
}
function solveNormalizedHomography(image,world){
  const rows=Array.from({length:8},()=>new Float64Array(9));
  for(let i=0;i<4;i++){
    const [x,y]=image[i],[u,v]=world[i];
    rows[2*i].set([x,y,1,0,0,0,-u*x,-u*y,u]);
    rows[2*i+1].set([0,0,0,x,y,1,-v*x,-v*y,v]);
  }
  for(let col=0;col<8;col++){
    let pivot=col;
    for(let row=col+1;row<8;row++)if(Math.abs(rows[row][col])>Math.abs(rows[pivot][col]))pivot=row;
    if(Math.abs(rows[pivot][col])<CAL_MIN_PIVOT)return null;
    if(pivot!==col){const tmp=rows[col];rows[col]=rows[pivot];rows[pivot]=tmp;}
    const div=rows[col][col];
    for(let j=0;j<9;j++)rows[col][j]/=div;
    for(let row=0;row<8;row++){
      if(row===col)continue;
      const factor=rows[row][col];
      for(let j=0;j<9;j++)rows[row][j]-=factor*rows[col][j];
    }
  }
  const h=new Float64Array(9);
  for(let i=0;i<8;i++)h[i]=rows[i][8];
  h[8]=1;
  return h;
}
function stableHomography(h,domain){
  let minScale=Infinity,maxScale=0;
  for(const [x,y] of domain){
    const denom=h[6]*x+h[7]*y+1;
    if(denom<CAL_MIN_DENOM)return false;
    const u=(h[0]*x+h[1]*y+h[2])/denom,v=(h[3]*x+h[4]*y+h[5])/denom;
    const dudx=(h[0]-u*h[6])/denom,dudy=(h[1]-u*h[7])/denom;
    const dvdx=(h[3]-v*h[6])/denom,dvdy=(h[4]-v*h[7])/denom;
    const major=(Math.hypot(dudx+dvdy,dvdx-dudy)+Math.hypot(dudx-dvdy,dvdx+dudy))/2;
    const minor=major===0?0:Math.abs(dudx*dvdy-dudy*dvdx)/major;
    minScale=Math.min(minScale,minor);
    maxScale=Math.max(maxScale,major);
  }
  return minScale>0&&Number.isFinite(maxScale)&&maxScale/minScale<=CAL_MAX_SCALE_RATIO;
}
function multiplyHomography(a,b){
  const out=new Float64Array(9);
  for(let i=0;i<3;i++)for(let j=0;j<3;j++)for(let k=0;k<3;k++)out[3*i+j]+=a[3*i+k]*b[3*k+j];
  return out;
}
function insideControls(x,y,controls){
  if(!Array.isArray(controls)||controls.length!==4)return false;
  let positive=false,negative=false;
  for(let i=0;i<4;i++){
    const a=controls[i].image_px,b=controls[(i+1)%4].image_px;
    const cross=(b[0]-a[0])*(y-a[1])-(b[1]-a[1])*(x-a[0]);
    if(cross>1e-8)positive=true;
    if(cross<-1e-8)negative=true;
  }
  return !(positive&&negative);
}
function rectGcpControls(points,widthM,heightM){
  if(!Array.isArray(points)||points.length!==4||!(widthM>0&&heightM>0))return null;
  const world=[[0,0],[Number(widthM),0],[Number(widthM),Number(heightM)],[0,Number(heightM)]];
  return points.map((p,i)=>({image_px:toPair(p),world_m:world[i]}));
}
function projectHomography(x,y,cal){
  if(!cal||!cal.homography||!insideControls(x,y,cal.controls))return null;
  const h=cal.homography,denom=h[6]*x+h[7]*y+h[8];
  if(!Number.isFinite(denom)||denom<CAL_MIN_DENOM)return null;
  const X=(h[0]*x+h[1]*y+h[2])/denom,Y=(h[3]*x+h[4]*y+h[5])/denom;
  return Number.isFinite(X)&&Number.isFinite(Y)?[X,Y]:null;
}
function calibrateHomography(cal,w,h,options={}){
  if(!cal||!cal.water_plane_confirmed)return {ok:false,reason:'CAL_UNVERIFIED'};
  const rawControls=cal.control_points||cal.controls;
  if(!Array.isArray(rawControls)||rawControls.length!==4)return {ok:false,reason:'CAL_DEGENERATE'};
  const controls=rawControls.map(pt=>({image_px:toPair(pt.image_px),world_m:toPair(pt.world_m)}));
  const image=controls.map(pt=>pt.image_px),world=controls.map(pt=>pt.world_m);
  for(let i=0;i<4;i++){
    const [x,y]=image[i],[wx,wy]=world[i];
    if(!Number.isFinite(x)||!Number.isFinite(y)||x<0||y<0||x>=w||y>=h)return {ok:false,reason:'CAL_OUTSIDE_DOMAIN'};
    if(!Number.isFinite(wx)||!Number.isFinite(wy))return {ok:false,reason:'CAL_DEGENERATE'};
  }
  const a=normalizeQuad(image),b=normalizeQuad(world);
  if(!a||a.scale<8||!b||!wellShapedQuad(a.points)||!wellShapedQuad(b.points))return {ok:false,reason:'CAL_DEGENERATE'};
  const normH=solveNormalizedHomography(a.points,b.points);
  if(!normH||!stableHomography(normH,a.points))return {ok:false,reason:'CAL_DEGENERATE'};
  const invScale=1/a.scale;
  const imgToNorm=new Float64Array([invScale,0,-a.center[0]*invScale,0,invScale,-a.center[1]*invScale,0,0,1]);
  const normToWorld=new Float64Array([b.scale,0,b.center[0],0,b.scale,b.center[1],0,0,1]);
  const homography=multiplyHomography(normToWorld,multiplyHomography(normH,imgToNorm));
  const calObj={
    ok:true,reason:'OK',mode:'gcp4',water_plane_confirmed:true,controls,
    homography:Array.from(homography),
    anchorTransform:options.anchorTransform||cal.anchorTransform||identityMotion,
    poseMode:options.poseMode||cal.poseMode||'compensated',
    maxStaticMotionPx:options.maxStaticMotionPx??cal.maxStaticMotionPx??POSE_FIXED_SHIFT_PX,
    maxShiftPx:options.maxShiftPx??cal.maxShiftPx??POSE_COMPENSATED_SHIFT_PX,
    sourceMode:options.sourceMode||cal.sourceMode||'custom4',
    width_m:options.width_m??cal.width_m??null,
    height_m:options.height_m??cal.height_m??null,
  };
  const tol=Math.max(1,b.scale)*1e-8;
  for(let i=0;i<4;i++){
    const p=projectHomography(image[i][0],image[i][1],calObj);
    if(!p||Math.hypot(p[0]-world[i][0],p[1]-world[i][1])>tol)return {ok:false,reason:'CAL_DEGENERATE'};
  }
  return calObj;
}
function projectMetricDisplacement(x0,y0,endX,endY,dt,w,h,cal,priorTransform=identityMotion,currentTransform=identityMotion){
  if(!cal||!(dt>0))return {valid:false,reason:'CAL_UNVERIFIED'};
  if(cal.mode==='gcp4'||cal.homography){
    const calT=cal.anchorTransform||identityMotion;
    const toAnchorStart=composeMotion(calT,inverseMotion(priorTransform||identityMotion));
    const toAnchorEnd=composeMotion(calT,inverseMotion(currentTransform||identityMotion));
    const p0=transformPoint(toAnchorStart,x0,y0),p1=transformPoint(toAnchorEnd,endX,endY);
    const a=projectHomography(p0.x,p0.y,cal),b=projectHomography(p1.x,p1.y,cal);
    if(!a||!b)return {valid:false,reason:'PROJECTION_INVALID'};
    const vx=(b[0]-a[0])/dt,vy=(b[1]-a[1])/dt;
    return {valid:true,x_m:a[0],y_m:a[1],end_x_m:b[0],end_y_m:b[1],vx,vy,speed:Math.hypot(vx,vy)};
  }
  const a=project(x0,y0,w,h,cal),b=project(endX,endY,w,h,cal);
  if(!a||!b)return {valid:false,reason:'PROJECTION_INVALID'};
  const vx=(b[0]-a[0])/dt,vy=(b[1]-a[1])/dt;
  return {valid:true,x_m:a[0],y_m:a[1],end_x_m:b[0],end_y_m:b[1],vx,vy,speed:Math.hypot(vx,vy)};
}
function evaluateMetricPose(currentPose,priorTransforms,w,h,cal,reference,refCheckOk){
  if(!cal)return {ok:false,reason:'CAL_UNVERIFIED',invalidate:false};
  const priors=Array.isArray(priorTransforms)?priorTransforms:[];
  if(cal.mode!=='gcp4'&&!cal.homography){
    if(!reference||!currentPose)return {ok:false,reason:'STATIC_REFERENCE_UNRELIABLE',invalidate:false};
    const refDrift=maxMotion(composeMotion(currentPose.transform,inverseMotion(reference.transform)),w,h);
    const pairMoved=priors.some(t=>maxMotion(composeMotion(currentPose.transform,inverseMotion(t)),w,h)>.5);
    const stable=!!refCheckOk&&refDrift<=.5&&!pairMoved;
    return stable?{ok:true,reason:'OK',mode:'fixed',invalidate:false}:{ok:false,reason:'CAMERA_MOVED',invalidate:true};
  }
  if(!currentPose||currentPose.rms>.85)return {ok:false,reason:'STATIC_REFERENCE_UNRELIABLE',invalidate:false};
  if(Math.abs(currentPose.scale-1)>POSE_ZOOM_LIMIT)return {ok:false,reason:'CAL_CONFIGURATION_CHANGED',invalidate:true};
  const fixed=cal.poseMode==='fixed';
  if(Math.abs(currentPose.angle)>POSE_ANGLE_LIMIT_DEG)return {ok:false,reason:'CAMERA_MOVED',invalidate:fixed};
  const calT=cal.anchorTransform||identityMotion;
  const driftPx=maxMotion(composeMotion(currentPose.transform,inverseMotion(calT)),w,h);
  const maxPriorDrift=priors.reduce((m,t)=>Math.max(m,maxMotion(composeMotion(t,inverseMotion(calT)),w,h)),0);
  const pairShiftPx=priors.reduce((m,t)=>Math.max(m,maxMotion(composeMotion(currentPose.transform,inverseMotion(t)),w,h)),0);
  if(fixed){
    const limit=cal.maxStaticMotionPx??POSE_FIXED_SHIFT_PX;
    if(driftPx>limit||maxPriorDrift>limit||pairShiftPx>limit)return {ok:false,reason:'CAMERA_MOVED',invalidate:true,driftPx,pairShiftPx};
    return {ok:true,reason:'OK',mode:'fixed',invalidate:false,driftPx,pairShiftPx};
  }
  const limit=cal.maxShiftPx??POSE_COMPENSATED_SHIFT_PX;
  if(driftPx>limit||maxPriorDrift>limit)return {ok:false,reason:'CAMERA_MOVED',invalidate:false,driftPx,pairShiftPx};
  return {ok:true,reason:'OK',mode:'compensated',invalidate:false,driftPx,pairShiftPx};
}
// Ideal pinhole, square pixels, centered principal point; delegates to 4-point homography when calibrated in gcp4 mode.
function project(x,y,w,h,c){
  if(c&&(c.mode==='gcp4'||c.homography))return projectHomography(x,y,c);
  const f=w/(2*Math.tan(c.fov*Math.PI/360)), p=c.pitch*Math.PI/180;
  const roll=(c.roll||0)*Math.PI/180;
  const a=(x-w/2)/f,b=(y-h/2)/f;
  const u=a*Math.cos(roll)+b*Math.sin(roll),v=-a*Math.sin(roll)+b*Math.cos(roll), z=Math.sin(p)+v*Math.cos(p);
  if(z<.15)return null;
  return [c.height*u/z,c.height*(Math.cos(p)-v*Math.sin(p))/z];
}
function inside(x,y,polygon){
  let result=false;
  for(let i=0,j=polygon.length-1;i<polygon.length;j=i++){
    const a=polygon[i],b=polygon[j];
    if((a.y>y)!==(b.y>y)&&x<(b.x-a.x)*(y-a.y)/(b.y-a.y)+a.x)result=!result;
  }
  return result;
}
function waterPatch(x,y,polygon,margin=radius+search){
  // Require the entire matching window to stay inside the confirmed polygon.
  if(polygon.length<3||!inside(x,y,polygon))return false;
  for(let i=0;i<polygon.length;i++){
    const a=polygon[i],b=polygon[(i+1)%polygon.length],dx=b.x-a.x,dy=b.y-a.y;
    const u=Math.max(0,Math.min(1,((x-a.x)*dx+(y-a.y)*dy)/(dx*dx+dy*dy||1)));
    if(Math.hypot(x-a.x-u*dx,y-a.y-u*dy)<=Math.SQRT2*margin)return false;
  }
  return true;
}
function growWater(rgba,w,h,x,y){
  // Seeded color region proposal; user must inspect and confirm it.
  const seed=[0,0,0];let samples=0;
  for(let j=Math.max(0,y-3);j<=Math.min(h-1,y+3);j++)for(let i=Math.max(0,x-3);i<=Math.min(w-1,x+3);i++){
    for(let c=0;c<3;c++)seed[c]+=rgba[(j*w+i)*4+c];samples++;
  }
  seed.forEach((v,c)=>seed[c]=v/samples);
  const mask=new Uint8Array(w*h),seen=new Uint8Array(w*h),queue=new Int32Array(w*h);
  let head=0,tail=0;const first=y*w+x;queue[tail++]=first;seen[first]=1;
  while(head<tail){
    const p=queue[head++],px=p%w,py=Math.floor(p/w),i=p*4;
    const distance=Math.hypot(rgba[i]-seed[0],rgba[i+1]-seed[1],rgba[i+2]-seed[2]);
    if(distance>62)continue;
    mask[p]=1;
    for(const q of [px>0?p-1:-1,px<w-1?p+1:-1,py>0?p-w:-1,py<h-1?p+w:-1]){
      if(q>=0&&!seen[q]){seen[q]=1;queue[tail++]=q;}
    }
  }
  return mask;
}
function maskPatch(x,y,mask,w,h,margin=radius+search){
  if(!mask||x<margin||y<margin||x>=w-margin||y>=h-margin)return false;
  for(let j=y-margin;j<=y+margin;j++)for(let i=x-margin;i<=x+margin;i++)if(!mask[j*w+i])return false;
  return true;
}
const identityMotion={a:1,b:0,tx:0,ty:0};
function transformPoint(t,x,y){
  return {x:t.a*x-t.b*y+t.tx,y:t.b*x+t.a*y+t.ty};
}
function inverseMotion(t){
  const d=t.a*t.a+t.b*t.b,a=t.a/d,b=-t.b/d;
  return {a,b,tx:-a*t.tx+b*t.ty,ty:-b*t.tx-a*t.ty};
}
function composeMotion(t,s){
  const p=transformPoint(t,s.tx,s.ty);
  return {a:t.a*s.a-t.b*s.b,b:t.b*s.a+t.a*s.b,tx:p.x,ty:p.y};
}
function maxMotion(t,w,h){
  return Math.max(...[[0,0],[w,0],[0,h],[w,h]].map(([x,y])=>{
    const p=transformPoint(t,x,y);return Math.hypot(p.x-x,p.y-y);
  }));
}
function fitSimilarity(points){
  if(points.length<2)return null;
  const n=points.length;
  const center=points.reduce((s,p)=>({x:s.x+p.x/n,y:s.y+p.y/n,u:s.u+p.u/n,v:s.v+p.v/n}),{x:0,y:0,u:0,v:0});
  let numA=0,numB=0,den=0;
  for(const p of points){
    const x=p.x-center.x,y=p.y-center.y,u=p.u-center.u,v=p.v-center.v;
    numA+=x*u+y*v;numB+=x*v-y*u;den+=x*x+y*y;
  }
  if(den<1)return null;
  const a=numA/den,b=numB/den;
  return {a,b,tx:center.u-a*center.x+b*center.y,ty:center.v-b*center.x-a*center.y};
}
function residual(t,p){const q=transformPoint(t,p.x,p.y);return Math.hypot(q.x-p.u,q.y-p.v);}
function distributed(points,w,h,minimum=6){
  if(points.length<minimum)return false;
  const xs=points.map(p=>p.x),ys=points.map(p=>p.y);
  if(Math.max(...xs)-Math.min(...xs)<w*.2||Math.max(...ys)-Math.min(...ys)<h*.12)return false;
  const p=points[0];
  let area=0;
  for(const q of points)for(const r of points)area=Math.max(area,Math.abs((q.x-p.x)*(r.y-p.y)-(q.y-p.y)*(r.x-p.x)));
  return area>=w*h*.025;
}
function robustMotion(points,w,h,total=points.length,manual=false){
  const minimum=manual?4:6;
  if(points.length<minimum)return null;
  const threshold=1.4;
  let best=[],bestError=Infinity;
  for(let i=0;i<points.length;i++)for(let j=i+1;j<points.length;j++){
    const p=points[i],q=points[j];
    if(Math.hypot(p.x-q.x,p.y-q.y)<Math.min(w,h)*.17)continue;
    const t=fitSimilarity([p,q]);if(!t)continue;
    const inliers=points.filter(v=>residual(t,v)<=threshold);
    const error=inliers.reduce((sum,v)=>sum+residual(t,v),0);
    if(inliers.length>best.length||inliers.length===best.length&&error<bestError){best=inliers;bestError=error;}
  }
  if(!distributed(best,w,h,minimum)||best.length<points.length*.7||best.length<total*(manual ? .65 : .45))return null;
  const transform=fitSimilarity(best);if(!transform)return null;
  const rms=Math.sqrt(best.reduce((sum,p)=>sum+residual(transform,p)**2,0)/best.length);
  const scale=Math.hypot(transform.a,transform.b),angle=Math.atan2(transform.b,transform.a)*180/Math.PI;
  if(rms>.85||scale<.88||scale>1.12||Math.abs(angle)>10||maxMotion(transform,w,h)>Math.min(w,h)*.27)return null;
  return {transform,inliers:best.length,matches:points.length,total,rms,scale,angle};
}
function regionMask(region,w,h){
  if(region.mask)return region.mask;
  const mask=new Uint8Array(w*h);
  for(let y=0;y<h;y++)for(let x=0;x<w;x++)mask[y*w+x]=inside(x,y,region.polygon)?1:0;
  return mask;
}
function dryPatch(x,y,mask,w,h,margin){
  if(x<margin||y<margin||x>=w-margin||y>=h-margin)return false;
  for(let j=y-margin;j<=y+margin;j++)for(let i=x-margin;i<=x+margin;i++)if(mask[j*w+i])return false;
  return true;
}
function chooseStaticFeatures(gray,region,w,h){
  const mask=regionMask(region,w,h),features=[],margin=radius+search+2;
  // One textured dry patch per cell keeps references spread around the view.
  for(let row=0;row<6;row++)for(let col=0;col<7;col++){
    let best=null;
    for(let y=Math.max(margin,Math.ceil(row*h/6));y<Math.min(h-margin,(row+1)*h/6);y+=6){
      for(let x=Math.max(margin,Math.ceil(col*w/7));x<Math.min(w-margin,(col+1)*w/7);x+=6){
        if(!dryPatch(x,y,mask,w,h,margin))continue;
        let gx=0,gy=0;
        for(let j=y-5;j<=y+5;j+=2)for(let i=x-5;i<=x+5;i+=2){
          gx+=Math.abs(gray[j*w+i+1]-gray[j*w+i-1]);
          gy+=Math.abs(gray[(j+1)*w+i]-gray[(j-1)*w+i]);
        }
        const score=Math.min(gx,gy)/36;
        if(score>=8&&(!best||score>best.score))best={x,y,score};
      }
    }
    if(best)features.push(best);
  }
  return features;
}
function manualFeature(gray,region,w,h,x,y,points){
  const margin=radius+search;
  if(x<margin||y<margin||x>=w-margin||y>=h-margin)return {error:'岸点离画面边缘太近，请选择稍内侧的标志物'};
  if(!dryPatch(x,y,regionMask(region,w,h),w,h,radius))return {error:'岸点匹配窗口与水域重叠，请选择更靠岸内的静止标志物'};
  if(points.some(p=>Math.hypot(p.x-x,p.y-y)<step))return {error:'岸点间距过小，请分散到两岸及画面上下'};
  let sum=0,square=0,n=0;
  for(let j=-radius;j<=radius;j+=2)for(let i=-radius;i<=radius;i+=2){const v=gray[(y+j)*w+x+i];sum+=v;square+=v*v;n++;}
  const variance=square/n-(sum/n)**2;
  if(variance<36)return {error:'该岸点纹理对比度不足，请选有清晰边缘的固定标记'};
  return {x,y,score:Math.sqrt(variance)};
}
function estimateMotion(anchor,gray,w,h){
  const manual=anchor?.referenceSource==='manual';
  if(!anchor||!distributed(anchor.features,w,h,manual?4:6))return null;
  const pairs=[];
  for(const p of anchor.features){
    const q=transformPoint(anchor.transform,p.x,p.y);
    const m=track(anchor.gray,gray,p.x,p.y,w,h,q.x,q.y);
    if(m)pairs.push({x:p.x,y:p.y,u:p.x+m.dx,v:p.y+m.dy});
  }
  const result=robustMotion(pairs,w,h,anchor.features.length,manual);
  return result?{...result,reference_source:manual?'manual':'automatic'}:null;
}
function warpRegion(region,t,w,h){
  if(!region.mask)return {polygon:region.polygon.map(p=>transformPoint(t,p.x,p.y)),mask:null};
  const mask=new Uint8Array(w*h),inv=inverseMotion(t);
  for(let y=0;y<h;y++)for(let x=0;x<w;x++){
    const q=transformPoint(inv,x,y),i=Math.round(q.x),j=Math.round(q.y);
    if(i>=0&&i<w&&j>=0&&j<h)mask[y*w+x]=region.mask[j*w+i];
  }
  return {polygon:[],mask};
}
function regionPatch(x,y,region,w,h){
  const margin=radius+search;
  if(x<margin||y<margin||x>=w-margin||y>=h-margin)return false;
  return region.mask?maskPatch(x,y,region.mask,w,h):waterPatch(x,y,region.polygon);
}
