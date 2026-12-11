let ttMemory = null;

function ai(state) {
  const {frame:F, round, arena:A, env:E, you:Y} = state;
  const P = E.powerups, R = E.tankR, C = E.cell, H = E.aiEvery;
  const W = A.width, D = A.height, walls = A.walls;
  const nx = Math.ceil(W/C), ny = Math.ceil(D/C), N = nx*ny;
  const hypot = Math.hypot, cos = Math.cos, sin = Math.sin;
  const clamp = (v,l,h) => Math.max(l,Math.min(h,v));
  const wrap = a => Math.atan2(sin(a),cos(a));
  const cell = (x,y) => clamp(Math.floor(y/C),0,ny-1)*nx + clamp(Math.floor(x/C),0,nx-1);
  const idle = {up:false,down:false,left:false,right:false,fire:false};
  if (!Y.alive) return idle;

  // Slab sweep against expanded walls. t is measured in units of (dx,dy).
  function cast(x,y,dx,dy,T,r) {
    let best=T+1, axis=0;
    function edge(t,a) {
      if (t>=-1e-6 && t<=T && t<best) {best=Math.max(0,t); axis=a;}
    }
    if(dx>1e-9) edge((W-r-x)/dx,1);
    if(dx< -1e-9) edge((r-x)/dx,1);
    if(dy>1e-9) edge((D-r-y)/dy,2);
    if(dy< -1e-9) edge((r-y)/dy,2);
    const ex=x+dx*T, ey=y+dy*T;
    const xl=Math.min(x,ex)-r,xh=Math.max(x,ex)+r;
    const yl=Math.min(y,ey)-r,yh=Math.max(y,ey)+r;
    for(let i=0;i<walls.length;i++){
      const b=walls[i];
      if(b.x>xh || b.x+b.w<xl || b.y>yh || b.y+b.h<yl) continue;
      let a=-Infinity,c=Infinity,d=-Infinity,e=Infinity;
      if(Math.abs(dx)>1e-9){
        a=(b.x-r-x)/dx; c=(b.x+b.w+r-x)/dx;
        if(a>c){const z=a;a=c;c=z;}
      }
      if(Math.abs(dy)>1e-9){
        d=(b.y-r-y)/dy; e=(b.y+b.h+r-y)/dy;
        if(d>e){const z=d;d=e;e=z;}
      }
      const t=Math.max(a,d);
      if(t>=-1e-5 && t<=Math.min(c,e,T) && t<best){
        best=Math.max(0,t); axis=a>d?1:2;
      }
    }
    return [best,axis];
  }
  const clear=(x,y,u,v,r)=>!cast(x,y,u-x,v-y,1,r)[1];
  if(!ttMemory || ttMemory.round!==round || F<ttMemory.f){
    const pts=Array.from({length:N},(_,i)=>({
      x:Math.min(W-C/2,(i%nx+.5)*C),y:Math.min(D-C/2,(Math.floor(i/nx)+.5)*C)
    }));
    const adj=pts.map(()=>[]);
    for(let i=0;i<N;i++) for(const j of [i%nx<nx-1?i+1:-1,i+nx]){
      if(j<0 || j>=N) continue;
      if(clear(pts[i].x,pts[i].y,pts[j].x,pts[j].y,R+.3)){
        adj[i].push(j);adj[j].push(i);
      }
    }
    ttMemory={round,pts,adj,hist:new Map(),nav:-100,scan:-100,shot:-999,
      mark:F,mx:Y.x,my:Y.y,unstick:0,act:[0,0],f:F};
  }
  const M=ttMemory; M.f=F;
  const enemies=[];
  for(const t of state.tanks) if(!t.isYou && t.alive){
    const h=M.hist.get(t.id), dt=h?F-h.f:0;
    const vx=dt>0?clamp((t.x-h.x)/dt,-E.vmax,E.vmax):0;
    const vy=dt>0?clamp((t.y-h.y)/dt,-E.vmax,E.vmax):0;
    enemies.push({...t,vx,vy});
    M.hist.set(t.id,{x:t.x,y:t.y,f:F});
  }
  if(!enemies.length) return idle;
  const src=cell(Y.x,Y.y), weapon=Y.weapon, type=weapon?weapon.type:'normal';
  if(F-M.mark>=60){
    if(hypot(Y.x-M.mx,Y.y-M.my)<12){M.unstick=F+36;M.nav=-999;}
    M.mark=F;M.mx=Y.x;M.my=Y.y;
  }
  if(M.src!==src || F-M.nav>=16){
    M.src=src;M.nav=F;
    const q=[src],dist=Array(N).fill(999),par=Array(N).fill(-1);
    dist[src]=0;
    for(let i=0;i<q.length;i++) for(const j of M.adj[q[i]]) if(dist[j]===999){
      dist[j]=dist[q[i]]+1;par[j]=q[i];q.push(j);
    }
    M.dist=dist;M.par=par;
  }
  const cost=t=>M.dist[cell(t.x,t.y)]*C+.45*hypot(t.x-Y.x,t.y-Y.y);
  enemies.sort((a,b)=>cost(a)-cost(b));
  let goal=enemies[0], bestGoal=cost(goal);
  for(const p of state.pickups){
    if(p.type==='shield'?Y.shield>0:!!weapon) continue;
    const v=cost(p)-(p.type==='shield'?310:195);
    if(v<bestGoal){goal=p;bestGoal=v;}
  }
  let waypoint=goal;
  if(F<M.unstick && M.adj[src].length){
    waypoint=M.pts[M.adj[src][(Math.floor(M.mark/60)+src)%M.adj[src].length]];
  } else if(!clear(Y.x,Y.y,goal.x,goal.y,R+1)){
    waypoint=M.pts[src];
    for(let j=cell(goal.x,goal.y),i=0;j>=0 && i<N;j=M.par[j],i++){
      const p=M.pts[j];
      if(clear(Y.x,Y.y,p.x,p.y,R+1)){waypoint=p;break;}
    }
  }

  // Piecewise continuous reflected trajectory, including collision times.
  function trace(x,y,vx,vy,T,r,limit,visit){
    let t=0;
    for(let k=0;k<=limit && t<T-1e-5;k++){
      const [hit,axis]=cast(x,y,vx,vy,T-t,r);
      const dt=Math.min(hit,T-t);
      if(visit(x,y,vx,vy,t,dt,k)) break;
      x+=vx*dt;y+=vy*dt;t+=dt;
      if(!axis) break;
      if(axis===1){vx=-vx;x+=Math.sign(vx)*.015;}
      else {vy=-vy;y+=Math.sign(vy)*.015;}
    }
    return {x,y,vx,vy};
  }
  const angleTo=t=>Math.atan2(t.y-Y.y,t.x-Y.x);
  const laser=type==='laser', sg=type==='shotgun', hm=type==='homing';
  const speed=laser?1:sg?P.shotgunSpeed:hm?P.homingSpeed:type==='frag'?P.fragSpeed:E.bspd;
  function shot(a){
    let sx=cos(a),sy=sin(a);
    const rad=laser?0:sg?P.shotgunR:hm?P.homingR:type==='frag'?P.fragR:2.5;
    const muzzle=Math.max(0,Math.min(15,cast(Y.x,Y.y,sx,sy,15,rad)[0]-.15));
    const inh=laser||hm?0:sg?P.shotgunInheritVel:.35;
    let score=-100, unsafe=false;
    trace(Y.x+sx*muzzle,Y.y+sy*muzzle,sx*speed+inh*Y.vx,sy*speed+inh*Y.vy,
      laser?P.laserMaxRange:hm?P.homingArmAge:Math.min(145,sg?P.shotgunLife:type==='frag'?P.fragLife:E.blife),
      rad,laser?P.laserMaxBounces:9,(x,y,vx,vy,t,dt,k)=>{
        let first=Infinity, value=-100;
        function test(u,v,ux,uy,r,start,self){
          if(start>dt) return;
          const dx=x-u,dy=y-v,ax=vx-ux,ay=vy-uy;
          const aa=ax*ax+ay*ay,bb=dx*ax+dy*ay;
          const disc=bb*bb-aa*(dx*dx+dy*dy-r*r);
          if(disc<0 || aa<1e-9)return;
          const root=Math.sqrt(disc), h=Math.max(start,(-bb-root)/aa);
          if(h>dt || h>(-bb+root)/aa || h>first)return;
          first=h; value=self?-999:100-(t+h)*(laser?.045:.43)-2*k;
        }
        for(const e of enemies){
          const lead=laser?0:Math.min(t,20)*.7;
          test(e.x+e.vx*lead,e.y+e.vy*lead,!laser&&t<20?e.vx*.35:0,!laser&&t<20?e.vy*.35:0,
            laser?P.laserHitDist:R+rad-1,0,false);
        }
        if(laser?k>0:true) test(Y.x,Y.y,0,0,laser?P.laserHitDist:R+rad+1,
          laser?0:Math.max(0,(sg?P.shotgunSelfSafe:hm?P.homingArmAge:E.selfSafe)-t),true);
        if(first<Infinity){score=value;unsafe=value< -900;return true;}
      });
    return unsafe?-999:score;
  }
  const sig=type+':'+enemies[0].id+':'+cell(enemies[0].x,enemies[0].y);
  if(F-M.scan>=16 || M.sig!==sig){
    M.scan=F;M.sig=sig;
    let bv=-Infinity,ba=angleTo(enemies[0]);
    const tryA=a=>{
      const s=shot(a)-6*Math.abs(wrap(a-Y.angle));
      if(s>bv){bv=s;ba=a;}
    };
    for(let i=0;i<32;i++)tryA(i*Math.PI/16);
    for(const e of enemies){
      const dt=laser?0:Math.min(26,hypot(e.x-Y.x,e.y-Y.y)/speed);
      tryA(Math.atan2(e.y+e.vy*dt-Y.y,e.x+e.vx*dt-Y.x));tryA(angleTo(e));
    }
    const base=ba;
    for(const off of [-.09,-.045,.045,.09]) tryA(base+off);
    M.ba=ba;M.bv=bv;
  }

  const T=H*8, hazards=Array.from({length:T},()=>[]);
  for(const b of state.bullets){
    const hom=b.kind==='homing',safe=b.owner!==Y.id?0:b.kind==='shrapnel'?0:b.kind==='shotgun'?P.shotgunSelfSafe:hom?P.homingArmAge:E.selfSafe;
    if(hypot(b.x-Y.x,b.y-Y.y)>(hypot(b.vx,b.vy)+E.vmax)*T+45) continue;
    let z=b;
    // Bound by both configured lifespan and the supplied life counter.
    const life=b.kind==='normal'?E.blife:b.kind==='frag'?P.fragLife:hom?P.homingLife:b.kind==='shotgun'?P.shotgunLife:P.shrapnelLife;
    const end=Math.min(T,life-b.age,b.life);
    for(let s=0;s<end;){
      let n=Math.min(end-s,hom?P.homingRepathEvery:end),vx=z.vx,vy=z.vy;
      if(hom && b.age+s>=P.homingArmAge){
        const tgt=b.targetId===Y.id?Y:enemies.find(e=>e.id===b.targetId) || Y;
        let wp=tgt;
        if(tgt===Y && !clear(z.x,z.y,Y.x,Y.y,b.r)){
          const j=M.par[cell(z.x,z.y)];if(j>=0)wp=M.pts[j];
        }
        const a=Math.atan2(vy,vx),d=wrap(Math.atan2(wp.y-z.y,wp.x-z.x)-a);
        const u=a+clamp(d,-P.homingTurn*n,P.homingTurn*n);
        vx=cos(u)*P.homingSpeed;vy=sin(u)*P.homingSpeed;
      }
      z=trace(z.x,z.y,vx,vy,n,b.kind==='normal'?2.5:b.r,10,(x,y,dx,dy,t,dt)=>{
        const start=s+t,stop=start+dt;
        for(let i=Math.floor(start);i<stop && i<T;i++){
          if(b.age+i+1<safe)continue;
          const l=Math.max(start,i),h=Math.min(stop,i+1);
          hazards[i].push([x+dx*(l-start),y+dy*(l-start),dx,dy,l-i,h-l,R+b.r+(hom?2:0)]);
        }
      });
      s+=n;
    }
  }

  const navA=angleTo(waypoint), attack=M.bv>25 && F>=M.unstick && !(weapon&&weapon.armed);
  let winner=-Infinity, chosen=[0,0];
  for(const throttle of [1,-1,0]) for(const steer of [0,-1,1]){
    let x=Y.x,y=Y.y,vx=Y.vx,vy=Y.vy,a=Y.angle,danger=0,wallLoss=0,align=0;
    const desired=attack?M.ba:navA+(throttle<0?Math.PI:0);
    for(let i=0;i<T;i++){
      let rot=steer;
      if(i>=H){
        if(i%H===0){const d=wrap(desired-a);rot=Math.abs(d)<.13?0:Math.sign(d);lastRot=rot;}
        else rot=lastRot;
      }
      var lastRot;
      a+=rot*E.turn;
      vx=(vx+cos(a)*throttle*E.acc)*E.fric;vy=(vy+sin(a)*throttle*E.acc)*E.fric;
      const v=hypot(vx,vy);if(v>E.vmax){vx*=E.vmax/v;vy*=E.vmax/v;}
      const ox=x,oy=y,[t,axis]=cast(x,y,vx,vy,1,R);
      x+=vx*Math.min(1,t);y+=vy*Math.min(1,t);
      if(axis){
        wallLoss+=.22;
        if(axis===1){x-=Math.sign(vx)*.02;vx*=-.2;}
        else {y-=Math.sign(vy)*.02;vy*=-.2;}
      }
      const ux=x-ox,uy=y-oy;
      for(const h of hazards[i]){
        const dx=h[0]-ox-ux*h[4],dy=h[1]-oy-uy*h[4],rx=h[2]-ux,ry=h[3]-uy;
        const l=clamp(-(dx*rx+dy*ry)/(rx*rx+ry*ry+.00001),0,h[5]);
        const gap=hypot(dx+rx*l,dy+ry*l)-h[6];
        danger=Math.max(danger,(gap<1?450+Math.min(12,1-gap)*7:Math.max(0,12-gap)*5)/(1+i*.04));
      }
      if(i===H-1)align=Math.abs(wrap(desired-a));
    }
    const progress=hypot(waypoint.x-Y.x,waypoint.y-Y.y)-hypot(waypoint.x-x,waypoint.y-y);
    const score=progress*(attack?.32:1)-align*(attack?30:7)-danger-wallLoss+
      (M.act[0]===throttle?.7:0)+(M.act[1]===steer?.45:0);
    if(score>winner){winner=score;chosen=[throttle,steer];}
  }
  M.act=chosen;
  let fire=false;
  if(type==='frag' && weapon.armed){
    const b=state.bullets.find(z=>z.id===weapon.projectileId && z.owner===Y.id);
    fire=!!b && weapon.armAge>=P.fragDetonateMinAge && hypot(b.x-Y.x,b.y-Y.y)>75 &&
      enemies.some(e=>hypot(e.x-b.x,e.y-b.y)<48 && clear(b.x,b.y,e.x,e.y,1));
  } else if(F>=M.shot && (weapon || Y.bullets<E.bmax)){
    const a=Y.angle+chosen[1]*E.turn;
    fire=shot(a)>28 && (!laser || shot(Y.angle)>28);
    if(sg){
      const scores=P.shotgunSpread.map(d=>shot(a+d));
      fire=scores.some(s=>s>45) && scores.every(s=>s> -900) &&
        clear(Y.x,Y.y,Y.x+cos(a)*36,Y.y+sin(a)*36,P.shotgunR);
    }
    if(hm && !fire){
      const range=P.homingSpeed*P.homingArmAge;
      const x=Y.x+range*cos(a),y=Y.y+range*sin(a);
      fire=clear(Y.x,Y.y,x,y,P.homingR) && enemies.some(e=>
        hypot(x-e.x,y-e.y)<range*.65 && clear(x,y,e.x,e.y,P.homingR));
    }
  }
  if(fire)M.shot=F+(sg?P.shotgunCooldown:E.fcool);
  return {up:chosen[0]>0,down:chosen[0]<0,left:chosen[1]<0,right:chosen[1]>0,fire};
}
