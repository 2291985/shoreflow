'use strict';
// Interactive, dependency-free grid graph cut. Color ratios reduce sensitivity
// to luminance changes; texture and boundary smoothness suppress bank leakage.
// The initial water prior is heuristic and always requires visual confirmation.
function segmentWater(rgba,w,h,prompts=[]){
  const cell=4, cols=Math.ceil(w/cell),rows=Math.ceil(h/cell),n=cols*rows;
  const features=new Array(n),prior=new Float64Array(n);
  const clamp=(v,a,b)=>Math.max(a,Math.min(b,v));
  for(let gy=0;gy<rows;gy++)for(let gx=0;gx<cols;gx++){
    const i=gy*cols+gx;let r=0,g=0,b=0,texture=0,count=0;
    for(let y=gy*cell;y<Math.min(h,(gy+1)*cell);y++)for(let x=gx*cell;x<Math.min(w,(gx+1)*cell);x++){
      const p=(y*w+x)*4; r+=rgba[p];g+=rgba[p+1];b+=rgba[p+2];count++;
      if(x>0)texture+=Math.abs(rgba[p]-rgba[p-4])+Math.abs(rgba[p+1]-rgba[p-3])+Math.abs(rgba[p+2]-rgba[p-2]);
      if(y>0)texture+=Math.abs(rgba[p]-rgba[p-w*4])+Math.abs(rgba[p+1]-rgba[p-w*4+1])+Math.abs(rgba[p+2]-rgba[p-w*4+2]);
    }
    r/=count;g/=count;b/=count;texture/=count*6;
    const sum=r+g+b+20, rg=(r-g)/sum, bg=(b-g)/sum, light=(r+g+b)/765;
    features[i]=[rg,bg,light,texture/60];
    const green=Math.max(0,-rg)*9+Math.max(0,-bg)*1.4*(rg<0?1:0);
    const warmth=Math.max(0,rg)*13, blue=Math.max(0,bg)*7;
    const center=1-Math.min(1,Math.hypot((gx+.5-cols/2)/(cols/2),(gy+.5-rows/2)/(rows/2))/1.4);
    prior[i]=clamp(.12+warmth+blue-green-.022*texture+.22*center,-1.6,1.6);
  }
  const exemplars=prompts.map(p=>({i:clamp(Math.floor(p.y/cell),0,rows-1)*cols+clamp(Math.floor(p.x/cell),0,cols-1),x:p.x/cell,y:p.y/cell,water:p.water}));
  const constraints=new Map(exemplars.map(p=>[p.i,p.water]));
  const distance=(a,b)=>Math.hypot((a[0]-b[0])*8,(a[1]-b[1])*6,(a[2]-b[2])*.55,(a[3]-b[3])*.65);
  // Adapt the weak generic prior to the current image. The central patch is
  // a candidate, not a verified water label. Compare both possible bank axes
  // and use the more dissimilar opposite edges as background exemplars.
  const foreground=[],sides=[[],[],[],[]];
  for(let y=1;y<rows;y+=3)for(let x=1;x<cols;x+=3){
    const i=y*cols+x,fx=(x+.5)/cols,fy=(y+.5)/rows;
    if(fx>.32&&fx<.68&&fy>.2&&fy<.8)foreground.push(features[i]);
    if(fx<.13)sides[0].push(features[i]);if(fx>.87)sides[1].push(features[i]);
    if(fy<.13)sides[2].push(features[i]);if(fy>.87)sides[3].push(features[i]);
  }
  function nearest(f,examples){
    let a=Infinity,b=Infinity,c=Infinity;
    for(const e of examples){
      const d=(f[0]-e[0])**2*100+(f[1]-e[1])**2*64+(f[2]-e[2])**2*.65+(f[3]-e[3])**2*1.3;
      if(d<a){c=b;b=a;a=d;}else if(d<b){c=b;b=d;}else if(d<c)c=d;
    }
    return Number.isFinite(c)?Math.sqrt((a+b+c)/3):Number.isFinite(a)?Math.sqrt(a):0;
  }
  if(foreground.length>=3&&sides.every(s=>s.length>=3)){
    const edgeDistances=sides.map(side=>side.reduce((v,f)=>v+nearest(f,foreground),0)/side.length);
    const axis=edgeDistances[0]+edgeDistances[1]>=edgeDistances[2]+edgeDistances[3]?0:2;
    const background=sides[axis].concat(sides[axis+1]);
    const contrast=(edgeDistances[axis]+edgeDistances[axis+1])/2;
    const meanRG=arr=>arr.reduce((s,f)=>s+f[0],0)/arr.length;
    const greenBank=meanRG(background)<-.012&&meanRG(foreground)-meanRG(background)>.025;
    if(contrast>.055)for(let i=0;i<n;i++){
      const fg=nearest(features[i],foreground),bg=nearest(features[i],background);
      const adaptive=clamp((bg-fg)*5,-1.3,1.3);
      prior[i]=clamp(greenBank?prior[i]+adaptive*.15:prior[i]*.55+adaptive-.08,-1.6,1.6);
    }
  }
  // Dinic max-flow/min-cut, with terminal costs supplied by the water prior
  // and positive/negative point appearances. Every prompt is a hard seed.
  const source=n,sink=n+1,graph=Array.from({length:n+2},()=>[]);
  function edge(a,b,c,reverse=0){
    const e={to:b,cap:c,rev:graph[b].length},f={to:a,cap:reverse,rev:graph[a].length};
    graph[a].push(e);graph[b].push(f);
  }
  for(let i=0;i<n;i++){
    const x=i%cols,y=Math.floor(i/cols);let positive=0,negative=0;
    for(const p of exemplars){
      const spatial=Math.hypot(x+.5-p.x,y+.5-p.y);
      const local=Math.exp(-spatial*spatial/50);
      const similarity=Math.exp(-distance(features[i],features[p.i])*2.1);
      const effect=1.8*local*(.25+.75*similarity);
      if(p.water)positive=Math.max(positive,effect);else negative=Math.max(negative,effect);
    }
    const score=prior[i]+positive-negative;
    const forced=constraints.get(i);
    edge(source,i,forced===true?1e5:Math.max(0,score));
    edge(i,sink,forced===false?1e5:Math.max(0,-score));
    for(const j of [x+1<cols?i+1:-1,y+1<rows?i+cols:-1]){
      if(j<0)continue;
      const weight=.14+.55*Math.exp(-distance(features[i],features[j])*3);
      edge(i,j,weight,weight);
    }
  }
  const level=new Int32Array(n+2),cursor=new Int32Array(n+2),queue=new Int32Array(n+2);
  function levels(){
    level.fill(-1);let head=0,tail=0;level[source]=0;queue[tail++]=source;
    while(head<tail){const v=queue[head++];for(const e of graph[v])if(e.cap>1e-7&&level[e.to]<0){level[e.to]=level[v]+1;queue[tail++]=e.to;}}
    return level[sink]>=0;
  }
  function send(v,f){
    if(v===sink)return f;
    for(;cursor[v]<graph[v].length;cursor[v]++){
      const e=graph[v][cursor[v]];
      if(e.cap<=1e-7||level[e.to]!==level[v]+1)continue;
      const amount=send(e.to,Math.min(f,e.cap));
      if(amount>1e-7){e.cap-=amount;graph[e.to][e.rev].cap+=amount;return amount;}
    }
    return 0;
  }
  while(levels()){cursor.fill(0);while(send(source,1e6)>1e-7){}}
  // Keep the largest contiguous proposed surface plus explicitly selected
  // water components. Remove small enclosed gaps unless marked as bank.
  const labels=Uint8Array.from(level.slice(0,n),v=>v>=0?1:0);
  function components(value){
    const visited=new Uint8Array(n),result=[];
    for(let i=0;i<n;i++){if(visited[i]||labels[i]!==value)continue;
      let head=0,tail=0,border=false,marked=false;queue[tail++]=i;visited[i]=1;
      while(head<tail){const p=queue[head++],x=p%cols,y=Math.floor(p/cols);
        if(!x||!y||x===cols-1||y===rows-1)border=true;
        if(constraints.get(p)===(value===1))marked=true;
        for(const q of [x?p-1:-1,x+1<cols?p+1:-1,y?p-cols:-1,y+1<rows?p+cols:-1])if(q>=0&&!visited[q]&&labels[q]===value){visited[q]=1;queue[tail++]=q;}
      }
      result.push({pixels:queue.slice(0,tail),border,marked});
    }
    return result;
  }
  const wet=components(1).sort((a,b)=>b.pixels.length-a.pixels.length);
  for(let i=1;i<wet.length;i++)if(!wet[i].marked)for(const p of wet[i].pixels)labels[p]=0;
  for(const gap of components(0))if(!gap.border&&!gap.marked&&gap.pixels.length<=Math.max(4,Math.round(n*.008)))for(const p of gap.pixels)labels[p]=1;
  const mask=new Uint8Array(w*h);
  for(let y=0;y<h;y++)for(let x=0;x<w;x++)mask[y*w+x]=labels[Math.floor(y/cell)*cols+Math.floor(x/cell)];
  return mask;
}
if(typeof module!=='undefined')module.exports={segmentWater};
