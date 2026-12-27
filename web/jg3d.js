/* 골든타임 AI — 지하차도 3D v2 (실사풍 · 시민 화면/재현 화면 공용)
   사용: var v = JG3D(canvas, geom); v.set(수심m, 시간당강수mm); v.jump(수심m); v.pause(true|false); v.resize(); v.view('gate'|'sec'); v.dispose();
   geom = {width, box_length, slope_in, slope_out, portal_depth, clearance, name(선택)}
   장면: U형 옹벽 접근로 → 지하차도 입구(이름판·높이제한·전광판·수위표) → 조명이 켜진 박스 내부.
   물은 가장 낮은 박스 바닥부터 차올라 경사로로 번진다(흙탕물). 수심 5cm 이상이면 '통제':
   전광판이 '진입금지'로 바뀌고, 차들은 물 앞에서 비상등을 켜고 멈춘다. 제원은 모식도용 값(확인된 제원 아님). */
(function () {
"use strict";
window.JG3D = function (canvas, geom, opts) {
opts = opts || {};
const clamp = (v, a, b) => Math.max(a, Math.min(b, v));
const lerp = (a, b, t) => a + (b - a) * t;
function rnd(seed) { let a = seed | 0; return function () { a = (a + 0x6d2b79f5) | 0; let t = Math.imul(a ^ (a >>> 15), 1 | a); t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t; return ((t ^ (t >>> 14)) >>> 0) / 4294967296; }; }

/* ================= 제원 ================= */
const g0 = geom || {};
const G = { w: clamp(+g0.width || 16, 6, 30), D: clamp(+g0.portal_depth || 6.5, 3, 12), si: clamp(+g0.slope_in || 0.06, 0.02, 0.15),
  so: clamp(+g0.slope_out || 0.06, 0.02, 0.15), box: clamp(+g0.box_length || 80, 14, 700) };
G.c = clamp(+g0.clearance || 4.5, 2.6, G.D - 1.2);
G.r1 = G.D / G.si; G.r2 = G.D / G.so; G.bx0 = G.r1; G.bx1 = G.r1 + G.box; G.L = G.bx1 + G.r2;
const TWIN = G.w >= 12.5;                     /* 넓으면 상·하행 두 칸(가운데 벽), 좁으면 한 칸 */
const MW = TWIN ? 0.9 : 0;                    /* 가운데 벽·중앙분리대 폭 */
const BW = TWIN ? G.w / 2 : G.w;              /* 한 칸 도로 폭 */
const ZW = TWIN ? MW / 2 + BW : G.w / 2;      /* 옹벽 안쪽 면 */
const WT = 0.7, ZR = ZW + WT;                 /* 벽 두께, 벽 바깥 면 */
const SB = -G.D + G.c, ST = SB + 0.9;         /* 천장(슬래브) 아래·위 */
const PH = 1.1, SW = 3.4;                     /* 난간 높이(지면 위), 보도 폭 */
const X0 = -150, X1 = G.L + 150, ZF = 240;
const A1 = Math.min(24, G.r1 * 0.45), A2 = Math.min(24, G.r2 * 0.45);   /* 꼭대기 종단곡선 길이 */
function roadY(x) {
  if (x <= -A1 / 2 || x >= G.L + A2 / 2) return 0;
  if (x < A1 / 2) return -G.si * (x + A1 / 2) * (x + A1 / 2) / (2 * A1);
  if (x <= G.bx0) return -G.si * x;
  if (x <= G.bx1) return -G.D;
  if (x < G.L - A2 / 2) return -G.D + G.so * (x - G.bx1);
  const d = x - (G.L + A2 / 2); return -G.so * d * d / (2 * A2);
}
const XW0 = -A1 / 2, XW1 = G.L + A2 / 2;       /* 물이 생길 수 있는 범위 */
const ROWS = TWIN ? [MW / 2 + 0.45, ZW - 0.45, -(MW / 2 + 0.45), -(ZW - 0.45)] : [ZW - 0.45, -(ZW - 0.45), 999, 999];
const LSP = 4.0, LX0 = G.bx0 + 2.0;            /* 터널 조명 간격 */
const NAME = (function () { let n = String(g0.name || opts.name || "").replace(/\(.*?\)/g, "").replace(/\s+/g, "").trim();
  if (!/지하차도$/.test(n) || n.length > 9 || /일대/.test(n)) n = "지하차도"; return n; })();

/* ================= 렌더러 ================= */
const stageEl = canvas.parentElement;
const renderer = new THREE.WebGLRenderer({ canvas, antialias: true, powerPreference: "high-performance" });
const DPRMAX = Math.min(window.devicePixelRatio || 1, 2);
renderer.setPixelRatio(DPRMAX);
renderer.outputEncoding = THREE.sRGBEncoding;
renderer.toneMapping = THREE.ACESFilmicToneMapping; renderer.toneMappingExposure = 1.0;
renderer.shadowMap.enabled = true; renderer.shadowMap.type = THREE.PCFSoftShadowMap;
const scene = new THREE.Scene();
const camera = new THREE.PerspectiveCamera(50, 1, 0.25, 6000);
const controls = new THREE.OrbitControls(camera, canvas);
controls.enableDamping = true; controls.dampingFactor = 0.08; controls.rotateSpeed = 0.55; controls.panSpeed = 0.7;
controls.minDistance = 5; controls.maxDistance = 420; controls.maxPolarAngle = Math.PI * 0.495;
const lin = (hex) => new THREE.Color(hex).convertSRGBToLinear();
const MAXANI = Math.min(8, renderer.capabilities.getMaxAnisotropy());

/* ================= 공유 값(셰이더) ================= */
const U = {
  uT: { value: 0 }, uLevel: { value: -99 }, uMax: { value: -99 }, uRain: { value: 0 }, uWet: { value: 0 }, uDay: { value: 1 },
  uBx0: { value: G.bx0 }, uBx1: { value: G.bx1 }, uSB: { value: SB }, uZW: { value: ZW }, uZR: { value: ZR }, uMW: { value: MW },
  uLsp: { value: LSP }, uLx0: { value: LX0 }, uRows: { value: new THREE.Vector4(ROWS[0], ROWS[1], ROWS[2], ROWS[3]) }, uLampOn: { value: 1 },
  uX0: { value: XW0 }, uX1: { value: XW1 }, uSi: { value: G.si }, uSo: { value: G.so },
  uMudS: { value: lin(0x9a8158) }, uMudD: { value: lin(0x4a3920) }, uFoam: { value: lin(0xe2d8c4) },
  uSkyTop: { value: lin(0x5d8fd0) }, uSkyHor: { value: lin(0xcfdfec) }, uSun: { value: new THREE.Vector3(0.4, 0.8, 0.3) }, uSunAmt: { value: 1 },
  uFlow: { value: 0 }, uInflow: { value: 0 }, uAmp: { value: 0.03 }, uFlash: { value: 0 }, uOpen: { value: 0 },
};
const GLN = `
float hash1(vec2 p){ p=fract(p*vec2(123.34,456.21)); p+=dot(p,p+45.32); return fract(p.x*p.y); }
vec2 hash2(vec2 p){ float n=hash1(p); return vec2(n, hash1(p+n*17.13+3.7)); }
float vnoise(vec2 x){ vec2 i=floor(x), f=fract(x); vec2 u=f*f*(3.-2.*f); float a=hash1(i), b=hash1(i+vec2(1.,0.)), c=hash1(i+vec2(0.,1.)), d=hash1(i+vec2(1.,1.)); return mix(mix(a,b,u.x),mix(c,d,u.x),u.y); }
vec3 noised(vec2 x){ vec2 i=floor(x), f=fract(x); vec2 u=f*f*(3.-2.*f); vec2 du=6.*f*(1.-f); float a=hash1(i), b=hash1(i+vec2(1.,0.)), c=hash1(i+vec2(0.,1.)), d=hash1(i+vec2(1.,1.));
  return vec3(a+(b-a)*u.x+(c-a)*u.y+(a-b-c+d)*u.x*u.y, du*(vec2(b-a,c-a)+(a-b-c+d)*u.yx)); }
float fbm(vec2 p){ float a=.5, s=0.; for(int i=0;i<4;i++){ s+=a*vnoise(p); p=p*2.03+vec2(1.7,9.2); a*=.5; } return s; }
vec2 fbmGrad(vec2 p){ vec2 g=vec2(0.); float a=.5, f=1.; for(int i=0;i<4;i++){ g+=a*f*noised(p).yz; p=p*2.03+vec2(1.7,9.2); f*=2.03; a*=.5; } return g; }
vec2 worley2(vec2 p){ vec2 i=floor(p), f=fract(p); float d1=8., d2=8.; for(int y=-1;y<=1;y++) for(int x=-1;x<=1;x++){ vec2 o=vec2(float(x),float(y)); vec2 r=o+hash2(i+o)-f; float d=dot(r,r); if(d<d1){ d2=d1; d1=d; } else if(d<d2){ d2=d; } } return vec2(sqrt(d1), sqrt(d2)); }
void addW(vec2 p, vec2 d, float wl, float a, float c, float ph, float t, inout float h, inout vec2 g){
  float k=6.2831853/wl; float f=k*(dot(d,p)-c*t)+ph; float e=sin(f)*.5+.5; h+=a*(2.*e*e-1.); g+=a*2.*e*cos(f)*k*d; }
float waves(vec2 p, float t, out vec2 g){ float h=0.; g=vec2(0.);
  addW(p, vec2(.985,.17), 5.0, .34, 1.9, 0.0, t, h, g); addW(p, vec2(.94,-.34), 2.9, .22, 1.5, 1.3, t, h, g);
  addW(p, vec2(.80,.60), 1.8, .13, 1.2, 2.1, t, h, g); addW(p, vec2(.74,-.67), 1.1, .08, 1.0, 4.2, t, h, g);
  addW(p, vec2(.29,.96), .7, .05, .8, 0.7, t, h, g); return h; }
`;
const UNI = `uniform float uT,uLevel,uMax,uRain,uWet,uDay,uBx0,uBx1,uSB,uZW,uZR,uMW,uLsp,uLx0,uLampOn,uX0,uX1,uSi,uSo,uSunAmt,uFlow,uInflow,uAmp,uFlash,uOpen;
uniform vec4 uRows; uniform vec3 uMudS,uMudD,uFoam,uSkyTop,uSkyHor,uSun;
`;
const OUT = "\n#include <tonemapping_fragment>\n#include <encodings_fragment>\n";

/* 기존 재질에: 터널 안 어둠 + 조명 웅덩이, 물속 흙탕물 빛깔, 젖은 자국, 빗방울 튐 */
const SHADE = `varying vec3 vWp;
` + UNI + GLN + `
float jgTun(vec3 p){ return step(uBx0-0.02,p.x)*step(p.x,uBx1+0.02)*step(p.y,uSB+0.04)*step(abs(p.z),uZW+0.06); }
vec3 jgLamp(vec3 p){ float dx=mod(p.x-uLx0,uLsp); dx=min(dx,uLsp-dx); float I=0.;
  for(int i=0;i<4;i++){ float zr=uRows[i]; if(zr>900.) continue; float dz=p.z-zr; float dy=(uSB-0.25)-p.y; I+=(0.45+0.55*exp(-dx*dx*0.5))/(1.0+(dz*dz+dy*dy)*0.34); }
  return vec3(1.0,0.90,0.74)*I*uLampOn; }
`;
const KIND = {
  road: `if(uRain>0.02 && tn<0.5 && uLevel<vWp.y-0.01){ vec2 q=vWp.xz*2.6; vec2 ci=floor(q); float h=hash1(ci); float ph=fract(uT*1.25+h*13.7); vec2 o=hash2(ci+3.1); float d=length(fract(q)-o);
      float r=0.04+0.30*ph; float ring=(1.-smoothstep(0.0,0.045,abs(d-r)))*(1.-ph)*step(h,uRain*0.75); c+=vec3(0.62,0.66,0.70)*ring*0.30*uDay; }`,
  wall: `c*=1.-0.16*uWet*(1.-tn);`,
  car: ``,
};
function inj(mat, kind) {
  mat.onBeforeCompile = (sh) => {
    Object.assign(sh.uniforms, U);
    sh.vertexShader = "varying vec3 vWp;\n" + sh.vertexShader.replace("#include <begin_vertex>", `#include <begin_vertex>
#ifdef USE_INSTANCING
  vWp=(modelMatrix*instanceMatrix*vec4(transformed,1.0)).xyz;
#else
  vWp=(modelMatrix*vec4(transformed,1.0)).xyz;
#endif`);
    sh.fragmentShader = SHADE + sh.fragmentShader.replace("#include <tonemapping_fragment>", `{
      vec3 c=gl_FragColor.rgb; vec3 alb=diffuseColor.rgb;
      float tn=jgTun(vWp);
      if(tn>0.5){ float dl=max(max(exp(-(vWp.x-uBx0)/3.6),exp(-(uBx1-vWp.x)/3.6)),uOpen*0.55); c*=mix(0.045,1.0,dl); c+=alb*jgLamp(vWp)*0.2; }
      ${KIND[kind] || ""}
      float uw=uLevel-vWp.y; float inC=step(uX0,vWp.x)*step(vWp.x,uX1)*step(abs(vWp.z),uZW+0.05);
      if(uw>0. && inC>0.5){ float k=1.-exp(-uw*5.0); vec3 mud=mix(uMudS,uMudD,1.-exp(-uw*1.3))*mix(uDay,0.22,tn); c=mix(c*vec3(0.72,0.6,0.42),mud,k*0.94); }
      float wet=inC*step(uw,0.)*smoothstep(-0.02,0.02,uMax-vWp.y); c*=1.-0.30*wet; c=mix(c,c*vec3(0.92,0.86,0.76),wet*0.5);
      gl_FragColor.rgb=c; }
      #include <tonemapping_fragment>`);
  };
  mat.customProgramCacheKey = () => "jg2-" + kind;
  return mat;
}

/* ================= 텍스처(캔버스로 직접 그림) ================= */
function C(w, h) { const c = document.createElement("canvas"); c.width = w; c.height = h; return [c, c.getContext("2d")]; }
function toTex(c, srgb) { const t = new THREE.CanvasTexture(c); t.wrapS = t.wrapT = THREE.RepeatWrapping; t.anisotropy = MAXANI; if (srgb !== false) t.encoding = THREE.sRGBEncoding; return t; }
function speck(x, w, h, n, r, f) { for (let i = 0; i < n; i++) f(x, r() * w, r() * h, r); }
function grain(x, w, h, n, amp, r, sz) { for (let i = 0; i < n; i++) { const k = r() < 0.5 ? 255 : 0; x.fillStyle = `rgba(${k},${k},${k},${r() * amp})`; const s = (sz || 1.5) * (0.4 + r()); x.fillRect(r() * w, r() * h, s, s); } }
function blotch(x, w, h, n, r, rgb, a0, a1, rmin, rmax) { for (let i = 0; i < n; i++) { const cx = r() * w, cy = r() * h, rr = rmin + r() * (rmax - rmin); const g = x.createRadialGradient(cx, cy, 0, cx, cy, rr); g.addColorStop(0, `rgba(${rgb},${a0 + r() * (a1 - a0)})`); g.addColorStop(1, `rgba(${rgb},0)`); x.fillStyle = g; x.fillRect(cx - rr, cy - rr, rr * 2, rr * 2); } }
const FONT = '"Pretendard","Noto Sans KR","Noto Sans CJK KR","Apple SD Gothic Neo","Malgun Gothic",sans-serif';
function asphalt(x, w, h, r, base) {
  x.fillStyle = base; x.fillRect(0, 0, w, h);
  blotch(x, w, h, 70, r, "255,255,255", 0.015, 0.045, 30, 170); blotch(x, w, h, 70, r, "0,0,0", 0.02, 0.06, 30, 170);
  for (let i = 0; i < (w * h) / 10; i++) { const v = r(); const k = v < 0.55 ? 18 + r() * 34 : 110 + r() * 95; x.fillStyle = `rgba(${k},${k},${k + 3},${0.12 + r() * 0.28})`; const s = 0.6 + r() * 1.9; x.fillRect(r() * w, r() * h, s, s); }
  x.strokeStyle = "rgba(14,14,16,.32)"; x.lineWidth = 1.3;
  for (let i = 0; i < 9; i++) { let px = r() * w, py = r() * h; x.beginPath(); x.moveTo(px, py); for (let k = 0; k < 14; k++) { px += (r() - 0.5) * 46; py += (r() - 0.5) * 30; x.lineTo(px, py); } x.stroke(); }
}
function wear(x, w, h, r, base, n) { for (let i = 0; i < n; i++) { x.fillStyle = base; x.globalAlpha = 0.25 + r() * 0.5; const s = 1 + r() * 3; x.fillRect(r() * w, r() * h, s, s); } x.globalAlpha = 1; }
const T = {};
/* 한 칸 도로: u = 진행 방향 12m, v = 가운데(0) → 바깥(1) */
T.road = (function () {
  const W = 1024, H = 512, [c, x] = C(W, H), r = rnd(3), pm = H / BW, pu = W / 12;
  asphalt(x, W, H, r, "#45484d");
  const band = (m, wd, a) => { const y = H - m * pm; const g = x.createLinearGradient(0, y - wd * pm, 0, y + wd * pm); g.addColorStop(0, "rgba(10,10,12,0)"); g.addColorStop(0.5, `rgba(10,10,12,${a})`); g.addColorStop(1, "rgba(10,10,12,0)"); x.fillStyle = g; x.fillRect(0, y - wd * pm, W, wd * 2 * pm); };
  const lane = TWIN ? [BW * 0.27, BW * 0.73] : [BW * 0.25, BW * 0.75];
  lane.forEach((m) => { band(m - 0.85, 0.32, 0.20); band(m + 0.85, 0.32, 0.20); blotch(x, W, H, 6, r, "20,18,14", 0.05, 0.1, 10, 40); });
  const line = (m, wd, col, dash) => { x.fillStyle = col; const y = H - m * pm - (wd * pm) / 2; if (dash) { x.fillRect(0, y, pu * 5, wd * pm); } else x.fillRect(0, y, W, wd * pm); };
  if (TWIN) { line(0.22, 0.15, "#e6b62e", false); line(BW / 2, 0.15, "#ecebe4", true); line(BW - 0.3, 0.2, "#ecebe4", false); }
  else { line(0.3, 0.2, "#ecebe4", false); line(BW / 2 - 0.13, 0.13, "#e6b62e", false); line(BW / 2 + 0.13, 0.13, "#e6b62e", false); line(BW - 0.3, 0.2, "#ecebe4", false); }
  wear(x, W, H, r, "#45484d", 2600); grain(x, W, H, 9000, 0.07, r, 2);
  return toTex(c);
})();
/* 옹벽(U형) 거푸집 무늬: 6m × 6m, v=0 이 노면 */
T.wall = (function () {
  const W = 1024, H = 1024, [c, x] = C(W, H), r = rnd(5);
  x.fillStyle = "#d7d9d5"; x.fillRect(0, 0, W, H); blotch(x, W, H, 40, r, "120,124,124", 0.03, 0.08, 40, 200); grain(x, W, H, 60000, 0.06, r, 2);
  for (let i = 0; i <= 4; i++) { const px = (i * W) / 4; x.fillStyle = "rgba(70,72,72,.42)"; x.fillRect(px - 2, 0, 3, H); x.fillStyle = "rgba(255,255,255,.35)"; x.fillRect(px + 1, 0, 2, H); }
  x.fillStyle = "rgba(80,82,82,.18)"; x.fillRect(0, H / 2 - 1, W, 2);
  for (let j = 0; j < 8; j++) for (let i = 0; i < 8; i++) { x.fillStyle = "rgba(60,62,64,.28)"; x.beginPath(); x.arc((i + 0.5) * W / 8, (j + 0.5) * H / 8, 3.2, 0, 7); x.fill(); }
  for (let i = 0; i < 70; i++) { const xx = r() * W, ww = 2 + r() * 16, hh = H * (0.1 + r() * 0.55); const g = x.createLinearGradient(0, 0, 0, hh); g.addColorStop(0, `rgba(66,68,66,${0.05 + r() * 0.12})`); g.addColorStop(1, "rgba(66,68,66,0)"); x.fillStyle = g; x.fillRect(xx, 0, ww, hh); }
  const g = x.createLinearGradient(0, H * 0.8, 0, H); g.addColorStop(0, "rgba(72,64,52,0)"); g.addColorStop(1, "rgba(72,64,52,.5)"); x.fillStyle = g; x.fillRect(0, H * 0.8, W, H * 0.2);
  return toTex(c);
})();
/* 터널 안 벽: 밝은 패널 + 아래쪽 어두운 띠, 6m × 6m (v=0 바닥) */
T.tile = (function () {
  const W = 1024, H = 1024, [c, x] = C(W, H), r = rnd(7), pm = H / 6;
  x.fillStyle = "#e9e7e0"; x.fillRect(0, 0, W, H); grain(x, W, H, 20000, 0.04, r, 2);
  for (let j = 0; j < 10; j++) for (let i = 0; i < 5; i++) { const v = 0.94 + r() * 0.07; x.fillStyle = `rgba(${Math.round(233 * v)},${Math.round(231 * v)},${Math.round(224 * v)},1)`; x.fillRect(i * W / 5 + 2, H - (j + 1) * 0.6 * pm + 2, W / 5 - 4, 0.6 * pm - 4); }
  x.fillStyle = "#4f565c"; x.fillRect(0, H - 1.0 * pm, W, 1.0 * pm); x.fillStyle = "#e0b22a"; x.fillRect(0, H - 1.0 * pm - 6, W, 6);
  blotch(x, W, H, 20, r, "60,56,50", 0.04, 0.1, 30, 120);
  const g = x.createLinearGradient(0, H - 1.6 * pm, 0, H); g.addColorStop(0, "rgba(50,46,40,0)"); g.addColorStop(1, "rgba(50,46,40,.35)"); x.fillStyle = g; x.fillRect(0, H - 1.6 * pm, W, 1.6 * pm);
  return toTex(c);
})();
T.ceil = (function () { const [c, x] = C(512, 512), r = rnd(9); x.fillStyle = "#7d8186"; x.fillRect(0, 0, 512, 512); grain(x, 512, 512, 22000, 0.08, r, 2); blotch(x, 512, 512, 20, r, "30,30,34", 0.05, 0.12, 30, 120); x.fillStyle = "rgba(30,30,34,.45)"; x.fillRect(0, 0, 4, 512); return toTex(c); })();
T.conc = (function () { const [c, x] = C(512, 512), r = rnd(11); x.fillStyle = "#cbccc8"; x.fillRect(0, 0, 512, 512); blotch(x, 512, 512, 30, r, "110,112,110", 0.03, 0.08, 20, 120); grain(x, 512, 512, 30000, 0.07, r, 1.8); return toTex(c); })();
T.sect = (function () { const [c, x] = C(512, 512), r = rnd(13); x.fillStyle = "#b9bab5"; x.fillRect(0, 0, 512, 512); grain(x, 512, 512, 26000, 0.12, r, 2.4);
  for (let i = 0; i < 260; i++) { x.fillStyle = `rgba(${90 + r() * 80},${90 + r() * 70},${85 + r() * 60},.5)`; x.beginPath(); x.ellipse(r() * 512, r() * 512, 2 + r() * 5, 1.5 + r() * 4, r() * 3, 0, 7); x.fill(); } return toTex(c); })();
T.soil = (function () {
  const [c, x] = C(512, 1024), r = rnd(15), w = 512, h = 1024; const L = [[0, "#6f5c47"], [0.05, "#8e7558"], [0.25, "#9e8667"], [0.48, "#8f7c68"], [0.7, "#9b907f"], [1, "#857d71"]];
  for (let i = 0; i < L.length - 1; i++) { const y0 = L[i][0] * h, y1 = L[i + 1][0] * h; x.fillStyle = L[i][1]; x.beginPath(); x.moveTo(0, y0); for (let k = 0; k <= 16; k++) x.lineTo((k * w) / 16, y0 + (i ? Math.sin(k * 0.9 + i) * 6 : 0)); x.lineTo(w, y1 + 8); x.lineTo(0, y1 + 8); x.fill(); }
  grain(x, w, h, 30000, 0.1, r, 2.2);
  for (let i = 0; i < 300; i++) { const yy = h * (0.4 + r() * 0.6); const k = r() < 0.5; x.fillStyle = k ? `rgba(225,218,204,${0.25 + r() * 0.25})` : `rgba(70,60,50,${0.18 + r() * 0.2})`; x.beginPath(); x.ellipse(r() * w, yy, 2 + r() * 6, 1.5 + r() * 4, r() * 3, 0, 7); x.fill(); }
  return toTex(c);
})();
T.pave = (function () { const [c, x] = C(512, 512), r = rnd(17); x.fillStyle = "#8f8a83"; x.fillRect(0, 0, 512, 512);
  for (let j = 0; j < 16; j++) for (let i = 0; i < 9; i++) { const v = 0.82 + r() * 0.3; const tone = r() < 0.12 ? [176, 150, 140] : [168, 166, 160]; x.fillStyle = `rgb(${Math.round(tone[0] * v)},${Math.round(tone[1] * v)},${Math.round(tone[2] * v)})`; const off = j % 2 ? 28 : 0; x.fillRect(i * 64 - off + 2, j * 32 + 2, 60, 28); }
  grain(x, 512, 512, 14000, 0.08, r, 1.6); return toTex(c); })();
T.grass = (function () { const [c, x] = C(512, 512), r = rnd(19); x.fillStyle = "#6f8a52"; x.fillRect(0, 0, 512, 512);
  for (let i = 0; i < 1600; i++) { x.fillStyle = `rgba(${50 + r() * 60},${80 + r() * 60},${30 + r() * 30},${0.12 + r() * 0.22})`; x.beginPath(); x.arc(r() * 512, r() * 512, 3 + r() * 16, 0, 7); x.fill(); }
  blotch(x, 512, 512, 14, r, "120,100,70", 0.08, 0.2, 20, 70); grain(x, 512, 512, 30000, 0.08, r, 2); return toTex(c); })();
T.stripe = (function () { const [c, x] = C(256, 64); x.fillStyle = "#1b1c1e"; x.fillRect(0, 0, 256, 64); x.fillStyle = "#f2c21b";
  for (let i = -2; i < 8; i++) { x.beginPath(); x.moveTo(i * 64, 64); x.lineTo(i * 64 + 32, 64); x.lineTo(i * 64 + 64, 0); x.lineTo(i * 64 + 32, 0); x.fill(); } return toTex(c); })();
T.rail = (function () { const [c, x] = C(64, 128); const g = x.createLinearGradient(0, 0, 0, 128); [[0, "#9aa1a6"], [0.12, "#e6e9ea"], [0.3, "#7e858a"], [0.5, "#c9cdd0"], [0.7, "#7e858a"], [0.88, "#e6e9ea"], [1, "#8d9499"]].forEach((s) => g.addColorStop(s[0], s[1])); x.fillStyle = g; x.fillRect(0, 0, 64, 128); return toTex(c); })();
T.fence = (function () { const [c, x] = C(256, 128); x.clearRect(0, 0, 256, 128); x.fillStyle = "#3d4a4f"; for (let i = 0; i < 16; i++) x.fillRect(i * 16 + 6, 10, 4, 112); x.fillRect(0, 6, 256, 9); x.fillRect(0, 112, 256, 8); const t = toTex(c); return t; })();
T.grate = (function () { const [c, x] = C(256, 64); x.fillStyle = "#26282b"; x.fillRect(0, 0, 256, 64); x.fillStyle = "#55595e"; for (let i = 0; i < 32; i++) x.fillRect(i * 8 + 2, 4, 4, 56); return toTex(c); })();
T.glow = (function () { const [c, x] = C(64, 64); const g = x.createRadialGradient(32, 32, 0, 32, 32, 32); g.addColorStop(0, "rgba(255,255,255,1)"); g.addColorStop(0.18, "rgba(255,255,255,.75)"); g.addColorStop(0.45, "rgba(255,255,255,.18)"); g.addColorStop(1, "rgba(255,255,255,0)"); x.fillStyle = g; x.fillRect(0, 0, 64, 64); return toTex(c); })();
/* 수위표: 0~3.2m, 800px/m */
T.gauge = (function () { const H = 2560, PM = 800, [c, x] = C(256, H); x.fillStyle = "#f6f5f0"; x.fillRect(0, 0, 256, H); x.strokeStyle = "#1b1f25"; x.lineWidth = 8; x.strokeRect(4, 4, 248, H - 8);
  for (let cm = 0; cm <= 320; cm += 5) { const y = H - (cm / 100) * PM; const red = Math.floor(cm / 50) % 2 === 0; x.fillStyle = red ? "#cf1f2b" : "#1b1f25"; const maj = cm % 10 === 0; x.fillRect(12, y - 5, maj ? 110 : 60, 10); }
  x.font = `900 78px ${FONT}`; x.textAlign = "right"; x.textBaseline = "middle"; for (let m = 0.5; m <= 3.01; m += 0.5) { x.fillStyle = "#1b1f25"; x.fillText(m.toFixed(1), 244, H - m * PM); }
  x.fillStyle = "#cf1f2b"; x.fillRect(0, H - 0.3 * PM - 3, 256, 6); const t = toTex(c); t.wrapS = t.wrapT = THREE.ClampToEdgeWrapping; return t; })();
T.name = (function () { const n = NAME.length, S = 160, [c, x] = C(S * n, S);
  for (let i = 0; i < n; i++) { const x0 = i * S; x.fillStyle = "#1a2531"; x.fillRect(x0 + 6, 6, S - 12, S - 12); x.strokeStyle = "#c9d2db"; x.lineWidth = 5; x.strokeRect(x0 + 14, 14, S - 28, S - 28);
    x.fillStyle = "#ffffff"; x.font = `800 98px ${FONT}`; x.textAlign = "center"; x.textBaseline = "middle"; x.fillText(NAME[i], x0 + S / 2, S / 2 + 6); }
  const t = toTex(c); t.wrapS = t.wrapT = THREE.ClampToEdgeWrapping; return t; })();
T.limit = (function () { const [c, x] = C(256, 256); x.clearRect(0, 0, 256, 256); x.fillStyle = "#ffffff"; x.beginPath(); x.arc(128, 128, 122, 0, 7); x.fill(); x.strokeStyle = "#d3202b"; x.lineWidth = 26; x.beginPath(); x.arc(128, 128, 108, 0, 7); x.stroke();
  x.fillStyle = "#16181b"; x.font = `900 66px ${FONT}`; x.textAlign = "center"; x.textBaseline = "middle"; x.fillText(G.c.toFixed(1) + "m", 128, 134);
  x.beginPath(); x.moveTo(128, 40); x.lineTo(112, 62); x.lineTo(144, 62); x.fill(); x.beginPath(); x.moveTo(128, 216); x.lineTo(112, 194); x.lineTo(144, 194); x.fill(); const t = toTex(c); t.wrapS = t.wrapT = THREE.ClampToEdgeWrapping; return t; })();
/* 전광판(VMS) */
const VMS = (function () { const [c, x] = C(512, 112); const t = toTex(c); t.wrapS = t.wrapT = THREE.ClampToEdgeWrapping; let key = "";
  function draw(mode, blink) { const k = mode + blink; if (k === key) return; key = k; x.fillStyle = "#0b0d10"; x.fillRect(0, 0, 512, 112); x.fillStyle = "#1a1d22"; x.fillRect(6, 6, 500, 100);
    const txt = mode === "stop" ? (blink ? "진입금지" : "침수 통제") : mode === "slow" ? "빗길 서행" : "안전 운전"; const col = mode === "stop" ? "#ff3b30" : mode === "slow" ? "#ffb020" : "#3ee07a";
    x.font = `900 70px ${FONT}`; x.textAlign = "center"; x.textBaseline = "middle"; x.shadowColor = col; x.shadowBlur = 18; x.fillStyle = col; x.fillText(txt, 256, 60); x.shadowBlur = 0;
    x.fillStyle = "rgba(0,0,0,.42)"; for (let yy = 8; yy < 106; yy += 5) x.fillRect(6, yy, 500, 2); for (let xx = 8; xx < 506; xx += 5) x.fillRect(xx, 6, 2, 100);
    t.needsUpdate = true; }
  draw("ok", 0); return { t, draw }; })();
/* 아파트 외벽 */
function facadeTex(seed, tint) { const [c, x] = C(512, 768), r = rnd(seed); x.fillStyle = tint; x.fillRect(0, 0, 512, 768);
  for (let f = 0; f < 10; f++) for (let u = 0; u < 4; u++) { const y0 = f * 76.8, x0 = u * 128; x.fillStyle = "rgba(0,0,0,.08)"; x.fillRect(x0 + 6, y0 + 10, 116, 52);
    const lit = r(); x.fillStyle = lit < 0.12 ? "#d9d2b8" : lit < 0.55 ? "#5a6b7a" : "#738593"; x.fillRect(x0 + 10, y0 + 14, 108, 34); x.fillStyle = "rgba(255,255,255,.18)"; x.fillRect(x0 + 10, y0 + 14, 108, 6);
    x.fillStyle = "rgba(255,255,255,.75)"; x.fillRect(x0 + 8, y0 + 48, 112, 3); x.fillStyle = "rgba(40,44,48,.35)"; for (let k = 0; k < 14; k++) x.fillRect(x0 + 10 + k * 8, y0 + 50, 2, 12); x.fillStyle = "rgba(255,255,255,.6)"; x.fillRect(x0 + 8, y0 + 62, 112, 4); }
  for (let u = 0; u <= 4; u++) { x.fillStyle = "rgba(0,0,0,.10)"; x.fillRect(u * 128 - 3, 0, 6, 768); }
  grain(x, 512, 768, 6000, 0.05, r, 2); return toTex(c); }
function gableTex(num, tint, accent) { const [c, x] = C(256, 768), r = rnd(num); x.fillStyle = tint; x.fillRect(0, 0, 256, 768); x.fillStyle = accent; x.fillRect(0, 0, 256, 60); x.fillRect(96, 60, 64, 708);
  x.fillStyle = "rgba(0,0,0,.55)"; x.font = `900 64px ${FONT}`; x.textAlign = "center"; x.fillText(String(num), 128, 150); grain(x, 256, 768, 3000, 0.05, r, 2); return toTex(c); }
function shopTex(seed) { const [c, x] = C(1024, 256), r = rnd(seed); x.fillStyle = "#d8d2c8"; x.fillRect(0, 0, 1024, 256);
  const names = ["약국", "편의점", "베이커리", "부동산", "카페", "분식", "세탁", "치킨"], cols = ["#1f7a4c", "#2b62c4", "#c4452b", "#7a3fb0", "#3b3b3b", "#d48a12", "#13808f", "#b02a54"];
  for (let i = 0; i < 4; i++) { const x0 = i * 256; x.fillStyle = "#38434d"; x.fillRect(x0 + 10, 150, 236, 100); x.fillStyle = "rgba(170,200,220,.55)"; x.fillRect(x0 + 16, 156, 224, 90);
    const k = Math.floor(r() * names.length); x.fillStyle = cols[k]; x.fillRect(x0 + 10, 108, 236, 38); x.fillStyle = "#fff"; x.font = `800 28px ${FONT}`; x.textAlign = "center"; x.textBaseline = "middle"; x.fillText(names[k], x0 + 128, 128);
    x.fillStyle = "#5e6f7d"; x.fillRect(x0 + 24, 24, 90, 60); x.fillRect(x0 + 140, 24, 90, 60); }
  return toTex(c); }

/* ================= 재질 ================= */
const std = (o, k) => { const m = new THREE.MeshStandardMaterial(o); return k ? inj(m, k) : m; };
const M = {
  road: std({ map: T.road, roughness: 0.86, metalness: 0, envMapIntensity: 0.6 }, "road"),
  wall: std({ map: T.wall, roughness: 0.9, envMapIntensity: 0.45 }, "wall"),
  wallD: std({ map: T.wall, roughness: 0.9, envMapIntensity: 0.45, side: THREE.DoubleSide }, "wall"),
  tile: std({ map: T.tile, roughness: 0.42, envMapIntensity: 0.55 }, "wall"),
  ceil: std({ map: T.ceil, roughness: 0.95, envMapIntensity: 0.2 }, "wall"),
  conc: std({ map: T.conc, roughness: 0.9, envMapIntensity: 0.45 }, "wall"),
  sect: std({ map: T.sect, roughness: 1, envMapIntensity: 0.3, side: THREE.DoubleSide }),
  soil: std({ map: T.soil, roughness: 1, envMapIntensity: 0.25, side: THREE.DoubleSide }),
  pave: std({ map: T.pave, roughness: 0.92, envMapIntensity: 0.4 }, "road"),
  grass: std({ map: T.grass, roughness: 1, envMapIntensity: 0.25 }),
  stripe: std({ map: T.stripe, roughness: 0.55, envMapIntensity: 0.5 }, "wall"),
  stripeD: std({ map: T.stripe, roughness: 0.55, envMapIntensity: 0.5, side: THREE.DoubleSide }, "wall"),
  rail: std({ map: T.rail, roughness: 0.38, metalness: 0.7, envMapIntensity: 0.9 }, "wall"),
  metal: std({ color: 0x6d757c, roughness: 0.42, metalness: 0.7, envMapIntensity: 0.8 }, "wall"),
  fence: std({ map: T.fence, alphaTest: 0.5, side: THREE.DoubleSide, roughness: 0.5, metalness: 0.45 }, "wall"),
  grate: std({ map: T.grate, roughness: 0.6, metalness: 0.5 }, "road"),
  gauge: std({ map: T.gauge, roughness: 0.5 }, "wall"),
  name: std({ map: T.name, roughness: 0.6 }, "wall"),
  limit: std({ map: T.limit, roughness: 0.5, transparent: true, alphaTest: 0.3 }, "wall"),
  vms: new THREE.MeshBasicMaterial({ map: VMS.t, toneMapped: false }),
  lampTube: new THREE.MeshBasicMaterial({ color: 0xfff1d6, toneMapped: false }),
  lampOff: std({ color: 0x9aa0a6, roughness: 0.4, metalness: 0.3 }, "wall"),
  pole: std({ color: 0x8c9399, roughness: 0.45, metalness: 0.6, envMapIntensity: 0.8 }, "wall"),
  roof: std({ color: 0x777b80, roughness: 0.9 }),
  trunk: std({ color: 0x5d4a3a, roughness: 1 }),
  leaf: std({ color: 0xffffff, roughness: 0.92, envMapIntensity: 0.3 }),
};
T.wall.repeat.set(1, 1);

/* ================= 하늘·빛 ================= */
const SKY_U = { uTop: { value: lin(0x5d8fd0) }, uHor: { value: lin(0xd2e0ec) }, uGnd: { value: lin(0x8b8f88) }, uCl: { value: lin(0xf5f7f9) }, uClD: { value: lin(0xb8c1ca) },
  uOver: { value: 0 }, uT: U.uT, uFlash: U.uFlash, uSunDir: { value: new THREE.Vector3() }, uSunAmt: U.uSunAmt };
function skyMat() { return new THREE.ShaderMaterial({ uniforms: SKY_U, side: THREE.BackSide, depthWrite: false, fog: false,
  vertexShader: `varying vec3 vD; void main(){ vD=normalize(position); vec4 p=projectionMatrix*modelViewMatrix*vec4(position,1.); gl_Position=p.xyww; }`,
  fragmentShader: `uniform vec3 uTop,uHor,uGnd,uCl,uClD,uSunDir; uniform float uOver,uT,uFlash,uSunAmt; varying vec3 vD;` + GLN + `
    void main(){ vec3 d=normalize(vD); float h=d.y; vec3 col=mix(uHor,uTop,pow(smoothstep(-0.02,0.75,h),0.75));
      col=mix(uGnd,col,smoothstep(-0.10,0.0,h));
      if(h>-0.03){ vec2 p=d.xz/(h+0.14)*1.4+vec2(uT*0.006,uT*0.003); float n=fbm(p), n2=fbm(p*2.4+5.1); float cov=mix(0.36,0.98,uOver);
        float cl=smoothstep(1.0-cov,1.0-cov+0.32,n*0.78+n2*0.32); vec3 cc=mix(uCl,uClD,clamp(smoothstep(0.35,1.0,n2)*0.85+uOver*0.35,0.,1.));
        col=mix(col,cc,cl*smoothstep(-0.03,0.10,h)); }
      float sd=max(dot(d,uSunDir),0.); col+=vec3(1.0,0.9,0.76)*(pow(sd,500.)*5.0+pow(sd,10.)*0.22)*uSunAmt;
      col*=1.0+uFlash*1.6; gl_FragColor=vec4(col,1.);` + OUT + `}` }); }
const skyDome = new THREE.Mesh(new THREE.SphereGeometry(3000, 32, 16), skyMat()); skyDome.frustumCulled = false; skyDome.renderOrder = -10; scene.add(skyDome);
const envScene = new THREE.Scene(); envScene.add(new THREE.Mesh(new THREE.SphereGeometry(50, 32, 16), skyMat()));
const pmrem = new THREE.PMREMGenerator(renderer); let envRT = null, envOver = -1;
function makeEnv(over) { if (Math.abs(over - envOver) < 0.2 && envRT) return; envOver = over; const old = envRT; envRT = pmrem.fromScene(envScene, 0.02); scene.environment = envRT.texture; if (old) old.dispose(); }
const hemi = new THREE.HemisphereLight(0xdfe9f3, 0x6d665c, 0.85); scene.add(hemi);
const sun = new THREE.DirectionalLight(0xfff1df, 1.7);
const SUNV = new THREE.Vector3(-0.55, 0.78, 0.42).normalize();
const SC = new THREE.Vector3(G.bx0 - 10, -G.D * 0.5, 0);
sun.position.copy(SC).addScaledVector(SUNV, 160); sun.target.position.copy(SC); scene.add(sun, sun.target);
sun.castShadow = true; sun.shadow.mapSize.set(2048, 2048); { const s = sun.shadow.camera; s.left = -95; s.right = 95; s.top = 70; s.bottom = -70; s.near = 20; s.far = 380; }
sun.shadow.bias = -0.0005; sun.shadow.normalBias = 0.4; sun.shadow.radius = 3;
SKY_U.uSunDir.value.copy(SUNV); U.uSun.value.copy(SUNV);
scene.fog = new THREE.Fog(0xd2e0ec, 160, 900);

/* ================= 나무: 줄기·가지를 직접 뻗고, 잎을 한 장씩 그린 잎 덩어리 카드를 가지 끝에 붙임 (외부 모델·사진 없음) ================= */
T.leaf = (function () {
  const N = 512, [c, x] = C(N, N), r = rnd(51); x.clearRect(0, 0, N, N); x.lineCap = "round";
  const twig = (x0, y0, a, len, w, d) => { const x1 = x0 + Math.cos(a) * len, y1 = y0 + Math.sin(a) * len; x.strokeStyle = "rgb(78,62,46)"; x.lineWidth = w; x.beginPath(); x.moveTo(x0, y0); x.lineTo(x1, y1); x.stroke();
    if (d > 0) { twig(x1, y1, a - 0.45 - r() * 0.35, len * 0.7, w * 0.62, d - 1); twig(x1, y1, a + 0.4 + r() * 0.35, len * 0.66, w * 0.6, d - 1); if (r() < 0.5) twig(x1, y1, a + (r() - 0.5) * 0.3, len * 0.6, w * 0.55, d - 1); } };
  twig(N / 2, N * 0.99, -Math.PI / 2, N * 0.26, 6, 4);
  const L = [];
  for (let i = 0; i < 1500; i++) { const an = r() * Math.PI * 2, rr = Math.sqrt(r()); const wob = 0.82 + 0.18 * Math.sin(an * 5 + 1.3) * Math.cos(an * 3); const rad = rr * N * 0.47 * wob;
    if (r() < Math.pow(rr, 4) * 0.85) continue; L.push([N / 2 + Math.cos(an) * rad, N * 0.47 + Math.sin(an) * rad * 0.92, rr]); }
  L.sort((a, b) => a[2] - b[2]);
  L.forEach(([lx, ly, rr]) => { const len = 12 + r() * 13, wid = len * (0.42 + r() * 0.12), rot = r() * Math.PI * 2;
    const sunlit = 0.72 + 0.45 * (1 - ly / N) * 0.7 + 0.25 * (1 - lx / N) * 0.5 + rr * 0.18 + (r() - 0.5) * 0.3;
    const pal = r(); const base = pal < 0.5 ? [58, 92, 34] : pal < 0.8 ? [72, 106, 40] : pal < 0.93 ? [96, 124, 52] : [44, 72, 30];
    const col = base.map((v) => Math.round(Math.min(255, v * sunlit)));
    x.save(); x.translate(lx, ly); x.rotate(rot); x.fillStyle = `rgb(${col[0]},${col[1]},${col[2]})`;
    x.beginPath(); x.moveTo(-len / 2, 0); x.bezierCurveTo(-len * 0.2, -wid, len * 0.25, -wid * 0.9, len / 2, 0); x.bezierCurveTo(len * 0.25, wid * 0.9, -len * 0.2, wid, -len / 2, 0); x.fill();
    x.fillStyle = "rgba(0,0,0,.18)"; x.beginPath(); x.moveTo(-len / 2, 0); x.bezierCurveTo(-len * 0.2, wid * 0.2, len * 0.25, wid * 0.9, len / 2, 0); x.bezierCurveTo(len * 0.25, wid * 0.9, -len * 0.2, wid, -len / 2, 0); x.fill();
    x.strokeStyle = "rgba(235,245,200,.22)"; x.lineWidth = 0.9; x.beginPath(); x.moveTo(-len / 2, 0); x.lineTo(len * 0.45, 0); x.stroke(); x.restore(); });
  const t = toTex(c); t.wrapS = t.wrapT = THREE.ClampToEdgeWrapping; return t;
})();
T.bark = (function () { const [c, x] = C(256, 512), r = rnd(53); x.fillStyle = "#6a5e52"; x.fillRect(0, 0, 256, 512);
  for (let i = 0; i < 140; i++) { const xx = r() * 256, w = 1.5 + r() * 5; x.fillStyle = `rgba(38,31,25,${0.25 + r() * 0.45})`; let y = 0; while (y < 512) { const h = 20 + r() * 90; x.fillRect(xx + (r() - 0.5) * 3, y, w, h); y += h + r() * 20; } }
  for (let i = 0; i < 260; i++) { x.fillStyle = `rgba(170,160,145,${0.12 + r() * 0.22})`; x.fillRect(r() * 256, r() * 512, 3 + r() * 9, 8 + r() * 30); }
  blotch(x, 256, 512, 20, r, "120,130,90", 0.05, 0.14, 10, 50); grain(x, 256, 512, 9000, 0.12, r, 2); return toTex(c); })();
function treeGeo(seed) {
  const r = rnd(seed), up = new THREE.Vector3(0, 1, 0), P = [], NN = [], UV = [], I = [], tips = [];
  function seg(a, b, ra, rb, v0) { const dir = new THREE.Vector3().subVectors(b, a), len = dir.length(); dir.normalize();
    const q = new THREE.Quaternion().setFromUnitVectors(up, dir), RS = ra > 0.09 ? 6 : 4, base = P.length / 3, rep = Math.max(1, Math.round(ra * 14));
    for (let k = 0; k <= 1; k++) { const rr = k ? rb : ra, c = k ? b : a; for (let j = 0; j <= RS; j++) { const an = (j / RS) * Math.PI * 2; const v = new THREE.Vector3(Math.cos(an), 0, Math.sin(an)).applyQuaternion(q);
      P.push(c.x + v.x * rr, c.y + v.y * rr, c.z + v.z * rr); NN.push(v.x, v.y, v.z); UV.push((j / RS) * rep, (v0 + (k ? len : 0)) / 1.6); } }
    for (let j = 0; j < RS; j++) { const a0 = base + j, a1 = a0 + 1, b0 = base + RS + 1 + j, b1 = b0 + 1; I.push(a0, b0, a1, a1, b0, b1); } }
  function grow(p, d, len, rad, depth) {
    const mid = p.clone().addScaledVector(d, len * 0.5), d2 = d.clone().add(new THREE.Vector3((r() - 0.5) * 0.35, 0.06, (r() - 0.5) * 0.35)).normalize(), end = mid.clone().addScaledVector(d2, len * 0.5);
    seg(p, mid, rad, rad * 0.86, 0); seg(mid, end, rad * 0.86, rad * 0.7, len * 0.5);
    if (depth >= 3) { tips.push([end, 1]); tips.push([mid.clone().lerp(end, 0.4), 0.8]); return; }
    const n = 2 + (r() < 0.5 ? 1 : 0);
    for (let i = 0; i < n; i++) { const an = (i / n) * Math.PI * 2 + r() * 1.4; const side = new THREE.Vector3(Math.cos(an), (r() - 0.5) * 0.4, Math.sin(an)); side.addScaledVector(d2, -side.dot(d2)).normalize();
      const sp = 0.38 + r() * 0.38; const nd = d2.clone().multiplyScalar(Math.cos(sp)).addScaledVector(side, Math.sin(sp)); nd.y += 0.1; nd.normalize();
      grow(end, nd, len * (0.68 + r() * 0.14), rad * 0.66, depth + 1); }
    if (depth >= 2) tips.push([mid.clone().lerp(end, 0.7), 0.9]);
  }
  const H0 = 2.3 + r() * 0.9, top = new THREE.Vector3((r() - 0.5) * 0.35, H0, (r() - 0.5) * 0.35);
  seg(new THREE.Vector3(0, -0.3, 0), new THREE.Vector3(0, 0.6, 0), 0.3, 0.24, 0); seg(new THREE.Vector3(0, 0.6, 0), top, 0.24, 0.19, 0.9);
  const nL = 4 + Math.floor(r() * 2);
  for (let i = 0; i < nL; i++) { const az = (i / nL) * Math.PI * 2 + r() * 0.9, el = 0.5 + r() * 0.42; grow(top, new THREE.Vector3(Math.sin(el) * Math.cos(az), Math.cos(el), Math.sin(el) * Math.sin(az)), 2.5 + r() * 0.9, 0.14, 1); }
  const trunk = new THREE.BufferGeometry(); trunk.setAttribute("position", new THREE.Float32BufferAttribute(P, 3)); trunk.setAttribute("normal", new THREE.Float32BufferAttribute(NN, 3)); trunk.setAttribute("uv", new THREE.Float32BufferAttribute(UV, 2)); trunk.setIndex(I);
  /* 잎 카드: 바깥을 향하도록, 그늘(안쪽)은 어둡게 */
  const cc = new THREE.Vector3(); tips.forEach(([t]) => cc.add(t)); cc.multiplyScalar(1 / tips.length); cc.y -= 0.6;
  let R = 0; tips.forEach(([t]) => { R = Math.max(R, Math.hypot(t.x - cc.x, (t.y - cc.y) * 0.8, t.z - cc.z)); });
  const LP = [], LN = [], LU = [], LC = [], LI = [];
  function card(cen, s, wgt) { const out = cen.clone().sub(cc), on = out.clone().normalize(); const nrm = on.clone().add(new THREE.Vector3((r() - 0.5) * 1.8, (r() - 0.3) * 1.2, (r() - 0.5) * 1.8)).normalize();
    const a1 = new THREE.Vector3().crossVectors(nrm, Math.abs(nrm.y) < 0.92 ? up : new THREE.Vector3(1, 0, 0)).normalize(), a2 = new THREE.Vector3().crossVectors(nrm, a1).normalize();
    const ro = r() * Math.PI * 2, u1 = a1.clone().multiplyScalar(Math.cos(ro)).addScaledVector(a2, Math.sin(ro)), u2 = new THREE.Vector3().crossVectors(nrm, u1);
    const sn = on.clone().multiplyScalar(0.8).addScaledVector(up, 0.5).normalize();
    const dn = Math.min(1, out.length() / R), hgt = clamp((cen.y - cc.y) / (R * 1.2) + 0.5, 0, 1); const ao = (0.42 + 0.58 * Math.pow(dn, 1.3)) * (0.78 + 0.22 * hgt) * wgt;
    const tint = 0.88 + r() * 0.24, warm = 0.97 + r() * 0.06, b = LP.length / 3;
    [[-1, -1, 0, 0], [1, -1, 1, 0], [1, 1, 1, 1], [-1, 1, 0, 1]].forEach(([i, j, uu, vv]) => { const p = cen.clone().addScaledVector(u1, (i * s) / 2).addScaledVector(u2, (j * s) / 2); LP.push(p.x, p.y, p.z); LN.push(sn.x, sn.y, sn.z); LU.push(uu, vv); LC.push(ao * tint * warm, ao * tint, ao * tint * 0.92); });
    LI.push(b, b + 1, b + 2, b, b + 2, b + 3); }
  tips.forEach(([t, w]) => { const n = 3 + Math.floor(r() * 2); for (let k = 0; k < n; k++) card(t.clone().add(new THREE.Vector3((r() - 0.5) * 1.5, (r() - 0.35) * 1.1, (r() - 0.5) * 1.5)), 1.5 + r() * 1.1, w); });
  for (let k = 0; k < 14; k++) { const a = r() * Math.PI * 2, rr = Math.sqrt(r()) * R * 0.55; card(cc.clone().add(new THREE.Vector3(Math.cos(a) * rr, (r() - 0.2) * R * 0.5, Math.sin(a) * rr)), 2.4 + r() * 0.8, 0.75); }
  const leaves = new THREE.BufferGeometry(); leaves.setAttribute("position", new THREE.Float32BufferAttribute(LP, 3)); leaves.setAttribute("normal", new THREE.Float32BufferAttribute(LN, 3)); leaves.setAttribute("uv", new THREE.Float32BufferAttribute(LU, 2)); leaves.setAttribute("color", new THREE.Float32BufferAttribute(LC, 3)); leaves.setIndex(LI);
  return { trunk, leaves };
}
const TREES = [11, 23, 37].map(treeGeo);
const leafM = new THREE.MeshStandardMaterial({ map: T.leaf, alphaTest: 0.42, side: THREE.DoubleSide, vertexColors: true, roughness: 0.82, metalness: 0, envMapIntensity: 0.45 });
leafM.onBeforeCompile = (sh) => { sh.fragmentShader = sh.fragmentShader.replace("#include <normal_fragment_begin>", "#include <normal_fragment_begin>\n\tnormal = normalize( vNormal );"); };   /* 잎 뒷면도 같은 밝기(뒤집지 않음) */
leafM.customProgramCacheKey = () => "jg2-leaf";
const leafDepth = new THREE.MeshDepthMaterial({ depthPacking: THREE.RGBADepthPacking, map: T.leaf, alphaTest: 0.42, side: THREE.DoubleSide });
const barkM = new THREE.MeshStandardMaterial({ map: T.bark, roughness: 0.95, envMapIntensity: 0.3 });

/* ================= 지형·구조물 ================= */
const world = new THREE.Group(); scene.add(world);
const nearG = new THREE.Group(); world.add(nearG);     /* 단면 보기에서 숨길 앞쪽(z>ZW) */
const secG = new THREE.Group(); secG.visible = false; world.add(secG);   /* 단면 보기 전용 */
function ribbon(xs, f) { const pos = [], uv = [], idx = []; xs.forEach((x, i) => { const [a, b] = f(x); pos.push(a[0], a[1], a[2], b[0], b[1], b[2]); uv.push(a[3], a[4], b[3], b[4]); if (i < xs.length - 1) { const k = i * 2; idx.push(k, k + 1, k + 2, k + 1, k + 3, k + 2); } });
  const g = new THREE.BufferGeometry(); g.setAttribute("position", new THREE.Float32BufferAttribute(pos, 3)); g.setAttribute("uv", new THREE.Float32BufferAttribute(uv, 2)); g.setIndex(idx); g.computeVertexNormals(); return g; }
function samples(a, b, step, keys) { const s = []; for (let x = a; x <= b + 1e-6; x += step) s.push(x); (keys || []).forEach((k) => { if (k > a && k < b) s.push(k); }); s.push(b); s.sort((p, q) => p - q); return s.filter((x, i) => i === 0 || x - s[i - 1] > 1e-4); }
function fixUV(g, f) { const p = g.attributes.position, uv = g.attributes.uv; for (let i = 0; i < p.count; i++) { const [u, v] = f(p.getX(i), p.getY(i), p.getZ(i)); uv.setXY(i, u, v); } uv.needsUpdate = true; }
function add(mesh, grp, cast, recv) { mesh.castShadow = !!cast; mesh.receiveShadow = recv !== false; (grp || world).add(mesh); return mesh; }
function boxAt(x0, x1, y0, y1, z0, z1, mat, grp, uvf, cast) { const g = new THREE.BoxGeometry(x1 - x0, y1 - y0, z1 - z0); g.translate((x0 + x1) / 2, (y0 + y1) / 2, (z0 + z1) / 2); if (uvf) fixUV(g, uvf); return add(new THREE.Mesh(g, mat), grp, cast !== false, true); }
function plane(w, h, mat, grp) { return add(new THREE.Mesh(new THREE.PlaneGeometry(w, h), mat), grp, false, true); }
const KEYS = [-A1 / 2, A1 / 2, 0, G.bx0, G.bx1, G.L - A2 / 2, G.L, G.L + A2 / 2];
const XC = Math.min(G.bx0 + 6, G.bx0 + Math.max(2, (G.box - 15) / 2)), XRW = Math.min(15, Math.max(7, G.box - 6)), XA = XC, XB = XC + XRW;   /* 위를 지나는 도로 */

const GAUGE = { p: new THREE.Vector3(), top: 3.2, set(x, z) { this.p.set(x, 0, z); } };
const STREET = { pts: null };
const XRM = { m: null };
(function build() {
  const xs = samples(X0, X1, 1.5, KEYS);
  /* 노면(칸마다) */
  const bores = TWIN ? [[MW / 2, 0, ZW, 1], [-ZW, 1, -MW / 2, 0]] : [[-ZW, 0, ZW, 1]];      /* [z, v, z, v] — 면이 위를 보도록 순서 고정 */
  bores.forEach(([za, va, zb, vb]) => add(new THREE.Mesh(ribbon(xs, (x) => { const y = roadY(x); return [[x, y, za, x / 12, va], [x, y, zb, x / 12, vb]]; }), M.road), world, false, true));
  if (TWIN) for (const [a, b] of [[G.bx0 - 3.0, G.bx0 + 0.2], [G.bx1 - 0.2, G.bx1 + 3.0]]) add(new THREE.Mesh(ribbon(samples(a, b, 0.5), (x) => { const y = roadY(x) - 0.002; return [[x, y, -MW / 2, x / 12, 0.02], [x, y, MW / 2, x / 12, 0.05]]; }), M.road), world, false, true);
  /* 입구 앞 배수 트렌치 */
  for (const xg of [G.bx0 - 1.2, G.bx1 + 1.2]) { const gm = plane(0.45, ZW * 2, M.grate); gm.rotation.x = -Math.PI / 2; gm.position.set(xg, roadY(xg) + 0.012, 0); fixUV(gm.geometry, (x, y) => [y / 0.9, x]); }
  /* 중앙분리대(노란·검정 경계석 + 가드레일 + 가로등) */
  if (TWIN) {
    const seg = [[X0, G.bx0 - 2.6], [G.bx1 + 2.6, X1]];
    seg.forEach(([a, b]) => { const sx = samples(a, b, 1.5, KEYS);
      for (const s of [-1, 1]) add(new THREE.Mesh(ribbon(sx, (x) => { const y = roadY(x); return [[x, y - 0.05, s * MW / 2, x / 1.6, 0], [x, y + 0.3, s * MW / 2, x / 1.6, 1]]; }), M.stripeD), world, false, true);
      add(new THREE.Mesh(ribbon(sx, (x) => { const y = roadY(x) + 0.3; return [[x, y, -MW / 2, x / 4, 0], [x, y, MW / 2, x / 4, 0.2]]; }), M.conc), world, false, true);
      const rl = add(new THREE.Mesh(ribbon(sx, (x) => { const y = roadY(x); return [[x, y + 0.58, 0, x / 4, 0], [x, y + 0.9, 0, x / 4, 1]]; }), new THREE.MeshStandardMaterial({ map: T.rail, roughness: 0.38, metalness: 0.7, side: THREE.DoubleSide })), world, true, true); inj(rl.material, "wall");
      const n = Math.floor((b - a) / 2.5), posts = new THREE.InstancedMesh(new THREE.BoxGeometry(0.12, 0.6, 0.12), M.metal, n); const d = new THREE.Object3D();
      for (let i = 0; i < n; i++) { const x = a + 1 + i * 2.5; d.position.set(x, roadY(x) + 0.6, 0); d.updateMatrix(); posts.setMatrixAt(i, d.matrix); } posts.castShadow = true; posts.frustumCulled = false; world.add(posts);
      for (const xe of [a, b]) { if (xe === X0 || xe === X1) continue; const cap = boxAt(xe - 0.3, xe + 0.3, roadY(xe) - 0.05, roadY(xe) + 0.3, -MW / 2, MW / 2, M.stripe); }
    });
  }
  /* 접근로 U형 옹벽 */
  const segs = [[0, G.bx0], [G.bx1, G.L]];
  for (const s of [-1, 1]) {
    const grp = s > 0 ? nearG : world;
    segs.forEach(([a, b]) => { const sx = samples(a, b, 1.5, KEYS);
      add(new THREE.Mesh(ribbon(sx, (x) => { const y = roadY(x); return [[x, y - 0.05, s * ZW, x / 6, 0], [x, PH, s * ZW, x / 6, (PH - y) / 6]]; }), M.wallD), grp, false, true);
      const ow = plane(b - a, PH + 0.1, M.wall, grp); ow.position.set((a + b) / 2, PH / 2 - 0.05, s * ZR); ow.rotation.y = s > 0 ? 0 : Math.PI; fixUV(ow.geometry, (x, y) => [x / 6, (y + PH / 2) / 6]);
      boxAt(a - 0.05, b + 0.05, PH, PH + 0.16, s > 0 ? ZW - 0.06 : -ZR - 0.06, s > 0 ? ZR + 0.06 : -ZW + 0.06, M.conc, grp, (x, y, z) => [x / 3, z / 3]);
      const f = plane(b - a, 1.25, M.fence, grp); f.position.set((a + b) / 2, PH + 0.16 + 0.62, s * (ZW + WT / 2)); fixUV(f.geometry, (x, y) => [x / 2.2, y / 1.25 + 0.5]); f.castShadow = true;
      for (const xe of [a, b]) { if (Math.abs(xe - G.bx0) < 1e-3 || Math.abs(xe - G.bx1) < 1e-3) continue; boxAt(xe - 0.3, xe + 0.3, roadY(xe) - 0.1, PH + 0.16, s > 0 ? ZW : -ZR, s > 0 ? ZR : -ZW, M.conc, grp); }
    });
    /* 지하차도 밖 연석 */
    for (const [a, b] of [[X0, 0], [G.L, X1]]) boxAt(a, b, -0.4, 0.15, s > 0 ? ZW : -ZR, s > 0 ? ZR : -ZW, M.conc, grp, (x, y, z) => [x / 3, z / 3], false);
  }
  /* 박스(터널) */
  for (const s of [-1, 1]) { const w = plane(G.box, G.c + 0.06, M.tile, s > 0 ? nearG : world); w.position.set((G.bx0 + G.bx1) / 2, -G.D + G.c / 2 - 0.03, s * ZW); w.rotation.y = s > 0 ? Math.PI : 0; fixUV(w.geometry, (x, y) => [x / 6, (y + G.c / 2) / 6]); }
  if (TWIN) { boxAt(G.bx0, G.bx1, -G.D - 0.05, SB, -MW / 2, MW / 2, M.tile, world, (x, y, z) => [(x + z) / 6, (y + G.D) / 6]);
    const pf = plane(MW, G.c, M.conc); pf.position.set(G.bx0 - 0.004, -G.D + G.c / 2, 0); pf.rotation.y = -Math.PI / 2;
    const pb = plane(MW, G.c, M.conc); pb.position.set(G.bx1 + 0.004, -G.D + G.c / 2, 0); pb.rotation.y = Math.PI / 2; }
  else { for (const s of [-1, 1]) for (const [xa, xb] of [[G.bx0 - 0.5, G.bx0 + 0.6], [G.bx1 - 0.6, G.bx1 + 0.5]]) boxAt(xa, xb, -G.D - 0.05, SB, s > 0 ? ZW - 0.6 : -ZW, s > 0 ? ZW : -ZW + 0.6, M.conc, world); }
  const ce = plane(G.box, ZW * 2, M.ceil); ce.rotation.x = Math.PI / 2; ce.position.set((G.bx0 + G.bx1) / 2, SB - 0.004, 0); fixUV(ce.geometry, (x, y) => [x / 4, y / 4]); ce.receiveShadow = true;
  boxAt(G.bx0, G.bx1, SB, ST, -ZR, ZW, M.conc, world, (x, y, z) => [(x + z) / 4, (y + z) / 4]);
  boxAt(G.bx0, G.bx1, SB, ST, ZW, ZR, M.conc, nearG, (x, y, z) => [(x + z) / 4, (y + z) / 4]);
  /* 입구 벽(헤드월) */
  for (const [xa, xb, face] of [[G.bx0, G.bx0 + 0.8, -1], [G.bx1 - 0.8, G.bx1, 1]]) {
    boxAt(xa, xb, SB, PH + 0.16, -ZR - 0.05, ZW, M.wall, world, (x, y, z) => [z / 6, (y - SB) / 6]);
    boxAt(xa, xb, SB, PH + 0.16, ZW, ZR + 0.05, M.wall, nearG, (x, y, z) => [z / 6, (y - SB) / 6]);
    const hf = plane(ZR * 2 + 0.1, 0.16, M.conc); hf.rotation.y = face < 0 ? -Math.PI / 2 : Math.PI / 2; hf.position.set(face < 0 ? xa - 0.005 : xb + 0.005, SB + 0.08, 0);
    const f = plane(ZR * 2 + 0.1, 1.25, M.fence); f.position.set((xa + xb) / 2, PH + 0.16 + 0.62, 0); f.rotation.y = Math.PI / 2; fixUV(f.geometry, (x, y) => [x / 2.2, y / 1.25 + 0.5]); f.castShadow = true;
  }
  /* 입구 표지: 이름판·높이제한·전광판 */
  const fx = G.bx0 - 0.012, H = PH + 0.16 - SB;
  const nmW = Math.min(NAME.length * 0.78, ZW * 1.6), nm = plane(nmW, nmW / NAME.length, M.name); nm.rotation.y = -Math.PI / 2; nm.position.set(fx, SB + H * 0.72, 0);
  const vmsZ = TWIN ? [MW / 2 + BW / 2, -(MW / 2 + BW / 2)] : [0];
  vmsZ.forEach((z) => { const vw = Math.min(3.6, BW * 0.5); const bk = boxAt(fx - 0.18, fx - 0.02, SB + 0.3, SB + 0.3 + vw * 0.23, z - vw / 2 - 0.08, z + vw / 2 + 0.08, std({ color: 0x23272c, roughness: 0.6, metalness: 0.4 }, "wall"));
    const vm = add(new THREE.Mesh(new THREE.PlaneGeometry(vw, vw * 0.2), M.vms), world, false, false); vm.rotation.y = -Math.PI / 2; vm.position.set(fx - 0.19, SB + 0.3 + vw * 0.115, z);
    const lz = z + (z < 0 ? -1 : 1) * Math.min(BW * 0.38, vw / 2 + 0.9); const lm = plane(0.86, 0.86, M.limit); lm.rotation.y = -Math.PI / 2; lm.position.set(fx - 0.01, SB + 0.3 + vw * 0.115, lz); });
  /* 수위표 (0 = 박스 바닥) */
  const gh = Math.min(3.2, G.c - 0.25); GAUGE.top = gh;
  const gz = TWIN ? 0 : ZW - 0.3, gx = TWIN ? G.bx0 - 0.02 : G.bx0 - 0.52; const gp = plane(TWIN ? 0.56 : 0.5, gh, M.gauge); gp.rotation.y = -Math.PI / 2; gp.position.set(gx, -G.D + gh / 2, gz);
  fixUV(gp.geometry, (x, y) => [x > 0 ? 1 : 0, (y + gh / 2) / 3.2]);
  GAUGE.set(gx - 0.05, gz + (TWIN ? 0.3 : -0.27));
  /* 터널 조명 */
  const cnt = Math.max(1, Math.floor((G.box - 3) / LSP)); const rows = ROWS.filter((z) => z < 900); const lg = new THREE.BoxGeometry(1.5, 0.12, 0.3);
  const lim = new THREE.InstancedMesh(lg, M.lampTube, cnt * rows.length); const d = new THREE.Object3D(); let k = 0; const gpos = [];
  for (let i = 0; i < cnt; i++) for (const z of rows) { const x = LX0 + i * LSP; if (x > G.bx1 - 1) continue; d.position.set(x, SB - 0.12, z); d.updateMatrix(); lim.setMatrixAt(k++, d.matrix); gpos.push(x, SB - 0.22, z); }
  lim.count = k; lim.frustumCulled = false; world.add(lim);
  const gg = new THREE.BufferGeometry(); gg.setAttribute("position", new THREE.Float32BufferAttribute(gpos, 3));
  world.add(new THREE.Points(gg, new THREE.PointsMaterial({ map: T.glow, color: 0xffd9a0, size: 2.6, sizeAttenuation: true, transparent: true, opacity: 0.95, depthWrite: false, blending: THREE.AdditiveBlending })));
  /* 가로등 */
  const poleX = []; for (let x = 14; x < G.bx0 - 10; x += 30) poleX.push(x); for (let x = G.L - 14; x > G.bx1 + 10; x -= 30) poleX.push(x);
  const heads = [];
  poleX.forEach((x, i) => { const zs = TWIN ? [0] : [i % 2 ? ZW + WT / 2 : -(ZW + WT / 2)]; zs.forEach((z) => { const y0 = TWIN ? roadY(x) + 0.3 : PH + 0.16; const hgt = TWIN ? 10.5 : 9;
    const p = add(new THREE.Mesh(new THREE.CylinderGeometry(0.09, 0.15, hgt, 10), M.pole), z > ZW ? nearG : world, true, true); p.position.set(x, y0 + hgt / 2, z);
    const arms = TWIN ? [-1, 1] : [z > 0 ? -1 : 1];
    arms.forEach((s) => { const arm = add(new THREE.Mesh(new THREE.CylinderGeometry(0.05, 0.06, 2.2, 8), M.pole), z > ZW ? nearG : world, true, true); arm.rotation.x = Math.PI / 2 - s * 0.25; arm.position.set(x, y0 + hgt - 0.15, z + s * 1.05);
      const hd = add(new THREE.Mesh(new THREE.BoxGeometry(0.75, 0.14, 0.32), M.lampOff), z > ZW ? nearG : world, true, true); hd.position.set(x, y0 + hgt - 0.38 + 0.22, z + s * 2.05); heads.push(x, y0 + hgt - 0.5 + 0.22, z + s * 2.05); }); }); });
  const hg = new THREE.BufferGeometry(); hg.setAttribute("position", new THREE.Float32BufferAttribute(heads, 3));
  STREET.pts = new THREE.Points(hg, new THREE.PointsMaterial({ map: T.glow, color: 0xffe2b0, size: 3.2, sizeAttenuation: true, transparent: true, opacity: 0, depthWrite: false, blending: THREE.AdditiveBlending })); world.add(STREET.pts);
  /* 보도·지면·위 도로 */
  const zs0 = ZR, zs1 = ZR + SW;
  for (const s of [-1, 1]) { const grp = s > 0 ? nearG : world;
    for (const [a, b] of [[X0, XA - 0.5], [XB + 0.5, X1]]) { boxAt(a, b, -0.3, 0.13, s > 0 ? zs0 : -zs1, s > 0 ? zs1 : -zs0, M.pave, grp, (x, y, z) => [x / 2, z / 2], false); }
    const gr = plane(X1 - X0, ZF - zs1, M.grass, grp); gr.rotation.x = -Math.PI / 2; gr.position.set((X0 + X1) / 2, 0, s * (zs1 + (ZF - zs1) / 2)); fixUV(gr.geometry, (x, y) => [x / 8, y / 8]); }
  const dk = plane(G.box - 1.6, ZW + ZR, M.pave); dk.rotation.x = -Math.PI / 2; dk.position.set((G.bx0 + G.bx1) / 2, 0.12, (ZW - ZR) / 2); fixUV(dk.geometry, (x, y) => [x / 2, y / 2]);
  const dk2 = plane(G.box - 1.6, WT, M.pave, nearG); dk2.rotation.x = -Math.PI / 2; dk2.position.set((G.bx0 + G.bx1) / 2, 0.12, ZW + WT / 2); fixUV(dk2.geometry, (x, y) => [x / 2, y / 2]);
  const xrTex = (function () { const [c, x] = C(512, 1024), r = rnd(31); asphalt(x, 512, 1024, r, "#46494e"); x.fillStyle = "#e6b62e"; x.fillRect(250, 0, 5, 1024); x.fillRect(259, 0, 5, 1024); x.fillStyle = "#ecebe4";
    for (const u of [0.27, 0.73]) for (let k = 0; k < 4; k++) x.fillRect(512 * u - 3, k * 256, 6, 120); x.fillRect(14, 0, 7, 1024); x.fillRect(491, 0, 7, 1024); wear(x, 512, 1024, r, "#46494e", 1500); return toTex(c); })();
  const xrM = std({ map: xrTex, roughness: 0.85, envMapIntensity: 0.6 }, "road"); XRM.m = xrM;
  for (const [za, zb, grp] of [[-ZF, ZW, world], [ZW, ZF, nearG]]) { const xr = plane(XRW, zb - za, xrM, grp); xr.rotation.x = -Math.PI / 2; xr.position.set(XA + XRW / 2, 0.15, (za + zb) / 2); fixUV(xr.geometry, (x, y) => [(x + XRW / 2) / XRW, y / 24]); }
  for (const xe of [XA - 0.5, XB + 0.5]) for (const [za, zb, grp] of [[-ZF, -zs1, world], [zs1, ZF, nearG]]) boxAt(xe - 1.6, xe + 1.6, -0.3, 0.13, za, zb, M.pave, grp, (x, y, z) => [x / 2, z / 2], false);
  /* 단면(단면 보기 전용): 흙 · 노면 기층 · 상판 · 덮개 흙 */
  const bT = 0.8, YB = -G.D - 70;
  const sh = new THREE.Shape(); sh.moveTo(X0, YB); sh.lineTo(X1, YB); sh.lineTo(X1, -bT); samples(X0, X1, 2, KEYS).reverse().forEach((x) => sh.lineTo(x, roadY(x) - bT)); sh.lineTo(X0, YB);
  const sf = add(new THREE.Mesh(new THREE.ShapeGeometry(sh), M.soil), secG, false, false); sf.position.z = ZW + 0.006; fixUV(sf.geometry, (x, y) => [x / 30, 1 + y / 40]);
  const bxs = samples(X0, X1, 2, KEYS); const base = add(new THREE.Mesh(ribbon(bxs, (x) => { const y = roadY(x); return [[x, y - bT, ZW + 0.008, x / 4, (y - bT) / 4], [x, y, ZW + 0.008, x / 4, y / 4]]; }), M.sect), secG, false, false);
  const cv = new THREE.Shape(); cv.moveTo(G.bx0, ST); cv.lineTo(G.bx1, ST); cv.lineTo(G.bx1, 0.12); cv.lineTo(G.bx0, 0.12); cv.lineTo(G.bx0, ST);
  const cvm = add(new THREE.Mesh(new THREE.ShapeGeometry(cv), M.soil), secG, false, false); cvm.position.z = ZW + 0.006; fixUV(cvm.geometry, (x, y) => [x / 30, 1 + y / 40]);
  const sl = plane(G.box, ST - SB, M.sect, secG); sl.position.set((G.bx0 + G.bx1) / 2, (SB + ST) / 2, ZW + 0.01); fixUV(sl.geometry, (x, y) => [x / 4, y / 4]);
  for (const [xa, xb] of [[G.bx0, G.bx0 + 0.8], [G.bx1 - 0.8, G.bx1]]) { const hw = plane(xb - xa, PH + 0.16 - ST, M.sect, secG); hw.position.set((xa + xb) / 2, (ST + PH + 0.16) / 2, ZW + 0.012); }
  /* 나무 (3가지 모양을 돌리고 크기를 바꿔 배치 · 그림자는 입구 근처만) */
  const r = rnd(23), tr = [], tx0 = G.bx0 - 115, tx1 = G.bx1 + 115;
  for (const s of [-1, 1]) for (let x = tx0; x < tx1; x += 12 + r() * 3) { if (x > XA - 5 && x < XB + 5) continue; tr.push([x, s * (zs1 + 1.7 + r() * 0.5)]); }
  for (const xe of [XA - 2.6, XB + 2.6]) for (let z = zs1 + 9; z < 85; z += 12 + r() * 2) for (const s of [-1, 1]) tr.push([xe + (xe < XA ? -2 : 2), s * z]);
  for (let i = 0; i < 20; i++) { const x = tx0 + r() * (tx1 - tx0), z = (r() < 0.5 ? -1 : 1) * (zs1 + 14 + r() * 60); if (x > XA - 10 && x < XB + 10) continue; tr.push([x, z]); }
  const lists = TREES.map(() => [[[], []], [[], []]]);
  tr.forEach(([x, z]) => { const cast = Math.abs(x - SC.x) < 85 && Math.abs(z) < 55 ? 1 : 0; lists[Math.floor(r() * TREES.length)][z > 0 ? 1 : 0][cast].push([x, z, 0.78 + r() * 0.32, r() * Math.PI * 2]); });
  lists.forEach((gl, v) => gl.forEach((byC, k) => byC.forEach((arr, cast) => { if (!arr.length) return; const grp = k ? nearG : world;
    const ti = new THREE.InstancedMesh(TREES[v].trunk, barkM, arr.length), li = new THREE.InstancedMesh(TREES[v].leaves, leafM, arr.length);
    arr.forEach(([x, z, sc, ry], i) => { d.position.set(x, 0, z); d.rotation.set(0, ry, 0); d.scale.set(sc, sc, sc); d.updateMatrix(); ti.setMatrixAt(i, d.matrix); li.setMatrixAt(i, d.matrix); });
    ti.castShadow = li.castShadow = !!cast; ti.receiveShadow = li.receiveShadow = true; li.customDepthMaterial = leafDepth; ti.frustumCulled = li.frustumCulled = false; grp.add(ti); grp.add(li); })));
  d.position.set(0, 0, 0); d.rotation.set(0, 0, 0); d.scale.set(1, 1, 1);
  /* 멀리 아파트·상가 */
  const tints = ["#eceae4", "#e9e4da", "#e4e8ea", "#efe9df"], acc = ["#7f9cb8", "#b48a6a", "#8fae8a", "#9a8fb8"];
  const bl = [[G.bx0 + 80, -150, 0], [G.bx0 + 150, -170, 0.15], [G.bx0 + 30, -190, -0.1], [G.bx0 - 60, -165, 0.05], [G.bx1 + 90, -140, 0.1], [G.L + 120, -60, 1.45], [G.L + 140, 60, 1.6], [G.L + 160, -150, 1.2], [G.bx0 - 120, 150, 0.0], [G.bx0 + 60, 175, -0.12], [G.bx0 + 170, 160, 0.1], [X0 + 40, -120, 1.5]];
  bl.forEach(([x, z, ry], i) => { const fl = 15 + Math.floor(r() * 10), h = fl * 2.8, w = 44 + r() * 14, dpt = 13; const ti = tints[i % 4];
    const fac = facadeTex(40 + i, ti); fac.repeat.set(w / 20, fl / 10); const gab = gableTex(101 + i, ti, acc[i % 4]);
    const fm = new THREE.MeshStandardMaterial({ map: fac, roughness: 0.85 }), gm = new THREE.MeshStandardMaterial({ map: gab, roughness: 0.9 });
    const b = new THREE.Mesh(new THREE.BoxGeometry(w, h, dpt), [gm, gm, M.roof, M.roof, fm, fm]); b.position.set(x, h / 2, z); b.rotation.y = ry; (z > 0 ? nearG : world).add(b); });
  [[XA - 18, -(zs1 + 26), 0], [XB + 22, -(zs1 + 28), 0], [XB + 22, zs1 + 28, Math.PI]].forEach(([x, z, ry], i) => { const st = shopTex(70 + i), sm = new THREE.MeshStandardMaterial({ map: st, roughness: 0.85 });
    const b = new THREE.Mesh(new THREE.BoxGeometry(26, 7.5, 14), [M.conc, M.conc, M.roof, M.roof, sm, sm]); b.position.set(x, 3.75, z); b.rotation.y = ry; b.castShadow = true; b.receiveShadow = true; (z > 0 ? nearG : world).add(b); });
})();

/* ================= 물(흙탕물) ================= */
const WV = UNI + GLN;
/* 수면 */
const surf = (function () {
  const xs = samples(XW0, XW1, 0.8, KEYS), nz = TWIN ? 20 : 16; const pos = [], gnd = [], idx = [];
  xs.forEach((x, i) => { for (let j = 0; j <= nz; j++) { const z = -ZW + (j / nz) * 2 * ZW; pos.push(x, 0, z); gnd.push(roadY(x)); if (i < xs.length - 1 && j < nz) { const a = i * (nz + 1) + j, b = a + nz + 1; idx.push(a, a + 1, b, a + 1, b + 1, b); } } });
  const g = new THREE.BufferGeometry(); g.setAttribute("position", new THREE.Float32BufferAttribute(pos, 3)); g.setAttribute("ground", new THREE.Float32BufferAttribute(gnd, 1)); g.setIndex(idx);
  const m = new THREE.ShaderMaterial({ uniforms: U, transparent: true, depthWrite: true, side: THREE.DoubleSide,
    vertexShader: WV + `attribute float ground; varying vec3 vW; varying vec3 vN; varying float vH; varying float vG;
      void main(){ vec3 p=position; float depth=uLevel-ground; float amp=uAmp*smoothstep(0.,0.5,depth)*(1.-0.5*smoothstep(uZW-1.0,uZW,abs(p.z)));
        vec2 g; float h=waves(p.xz*1.3,uT,g); p.y=uLevel+h*amp; vH=h; vG=ground; vN=normalize(vec3(-g.x*amp*1.3,1.,-g.y*amp*1.3));
        vec4 wp=modelMatrix*vec4(p,1.); vW=wp.xyz; gl_Position=projectionMatrix*viewMatrix*wp; }`,
    fragmentShader: WV + `varying vec3 vW; varying vec3 vN; varying float vH; varying float vG;
      vec3 skyCol(vec3 r){ return mix(uSkyHor,uSkyTop,smoothstep(0.0,0.6,max(r.y,0.))); }
      void main(){ float depth=uLevel-vG; if(depth<=0.0) discard;
        float inBox=step(uBx0-0.05,vW.x)*step(vW.x,uBx1+0.05); if(inBox>0.5 && uLevel>uSB-0.04) discard;
        float dl=max(max(exp(-(vW.x-uBx0)/4.5),exp(-(uBx1-vW.x)/4.5)),uOpen*0.6); float tn=inBox*(1.0-dl);
        float dist=length(cameraPosition-vW); float near=1.-smoothstep(18.,110.,dist);
        vec2 p=vW.xz; float t=uT; float onRamp=1.0-inBox;
        float dirx=vW.x<(uBx0+uBx1)*0.5?1.0:-1.0; vec2 flow=vec2(dirx,0.)*(0.25+1.4*uFlow*(0.4+0.6*onRamp));
        vec2 gd=fbmGrad(p*0.8-flow*t*0.6)*0.09+fbmGrad(p*2.4-flow*t*0.9+vec2(0.,t*0.25))*0.045*near;
        vec2 rip=vec2(0.);
        if(uRain>0.01 && near>0.05 && tn<0.5){ vec2 q=p*1.6; vec2 ci=floor(q);
          for(int y=-1;y<=1;y++) for(int x=-1;x<=1;x++){ vec2 c=ci+vec2(float(x),float(y)); vec2 hh=hash2(c); float ph=fract(t*0.9+hh.x); vec2 dv=q-(c+hh); float d=length(dv); float rr=ph;
            float ring=sin((d-rr)*32.)*exp(-pow((d-rr)*8.,2.))*(1.-ph); rip+=dv/(d+1e-3)*ring*step(hash1(c+floor(t*0.9+hh.x)*1.37),uRain); } }
        float calm=smoothstep(0.,0.12,depth);
        vec3 n=normalize(vN+vec3(-gd.x-rip.x*0.3*near,0.,-gd.y-rip.y*0.3*near)*calm);
        vec3 V=normalize(cameraPosition-vW); float NV=max(dot(n,V),0.0); float F=0.02+0.98*pow(1.0-NV,5.0);
        vec3 R=reflect(-V,n); R.y=max(R.y,0.03); R=normalize(R); vec3 refl=skyCol(R)*(1.0-tn)*(1.0+uFlash*1.2);
        { float tW=1e5, tH=1e5; vec3 wallC=vec3(0.52,0.53,0.52)*uDay;
          if(abs(R.z)>1e-3){ float zt=R.z>0.?uZW:-uZW; float t1=(zt-vW.z)/R.z; if(t1>0.) tW=t1; }
          if(R.x>1e-3 && vW.x<uBx0){ tH=(uBx0-vW.x)/R.x; } else if(R.x<-1e-3 && vW.x>uBx1){ tH=(uBx1-vW.x)/R.x; }
          if(inBox<0.5){
            if(tW<tH){ vec3 hp=vW+R*tW; if(hp.y<1.25){ float ib=step(uBx0,hp.x)*step(hp.x,uBx1); vec3 wc=mix(wallC,vec3(0.03),ib); wc*=0.85+0.15*sin(hp.x*1.5); refl=mix(refl,wc,smoothstep(1.25,1.05,hp.y)); } }
            else if(tH<1e4){ vec3 hp=vW+R*tH; if(hp.y<1.25){ float open=step(hp.y,uSB)*step(uMW*0.5,abs(hp.z))*step(abs(hp.z),uZW); vec3 hc=mix(wallC*1.05,vec3(0.012,0.012,0.014),open);
                float lampRow=open*exp(-pow((hp.y-(uSB-0.15))/0.12,2.))*uLampOn; hc+=vec3(1.0,0.86,0.62)*lampRow*0.8; refl=mix(refl,hc,smoothstep(1.25,1.05,hp.y)); } } } }
        if(inBox>0.5){ float tt=(uSB-vW.y)/max(R.y,0.03); vec3 hp=vW+R*tt; float dx=mod(hp.x-uLx0,uLsp); dx=min(dx,uLsp-dx); float lamp=0.;
          for(int i=0;i<4;i++){ float zr=uRows[i]; if(zr>900.) continue; float dz=(hp.z-zr)/0.2; lamp+=exp(-dz*dz)*exp(-dx*dx/0.42); }
          lamp*=step(uBx0+0.5,hp.x)*step(hp.x,uBx1-0.5)*uLampOn; refl+=vec3(0.018,0.019,0.021)*tn+vec3(1.0,0.84,0.60)*lamp*1.5; }
        float lv=mix(uDay,0.13,tn); float dd=1.0-exp(-depth*1.5);
        vec3 body=mix(uMudS,uMudD,dd)*lv; float crest=clamp(vH*0.5+0.5,0.,1.); body*=0.9+0.2*crest;
        float turb=fbm(p*0.09+vec2(t*0.015,-t*0.01)); body*=0.84+0.32*turb;                 /* 흙탕물 농도 얼룩(큰 무늬) */
        float silt=smoothstep(0.45,0.8,fbm(p*0.35-flow*t*0.2+7.1))*0.18; body=mix(body,uMudS*lv*1.08,silt);
        float Fr=clamp(F*1.3+0.04*(1.0-tn),0.,1.);
        vec3 col=mix(body,max(refl,body*0.6),Fr);   /* 어두운 터널 반사가 검은 얼룩처럼 보이지 않게 */
        vec3 H=normalize(uSun+V); col+=vec3(1.,0.97,0.9)*pow(max(dot(n,H),0.),240.)*1.8*uSunAmt*(1.-inBox);
        vec2 pw=p+0.6*vec2(fbm(p*0.5+vec2(t*0.1,0.)),fbm(p*0.5+vec2(5.2,-t*0.08)))-flow*t*0.45;
        float stN=fbm(vec2(pw.x*0.55,pw.y*2.6)+vec2(0.,t*0.05)); float lace=smoothstep(0.6,0.88,stN)*mix(0.45,1.,near);   /* 물결 방향으로 길게 끌리는 거품 줄 */
        vec2 w=worley2(pw*2.2); float edgeZ=1.-smoothstep(0.,1.2,uZW-abs(vW.z)); lace=max(lace,(1.-smoothstep(0.03,0.16,w.y-w.x))*0.45*near*edgeZ);
        float brk=smoothstep(0.35,0.7,fbm(pw*1.3+3.3));
        float mask=(1.-smoothstep(0.0,0.045,depth))*0.9;
        mask+=(1.-smoothstep(0.0,0.45,uZW-abs(vW.z)))*(0.25+0.4*uFlow);
        if(uMW>0.){ float md=abs(abs(vW.z)-uMW*0.5); float ex=inBox>0.5?1.0:step(depth,0.32); mask+=(1.-smoothstep(0.0,0.35,md))*ex*(0.3+0.35*uFlow); }
        mask+=uInflow*onRamp*exp(-depth*7.0)*0.35+brk*uFlow*0.04; mask=clamp(mask,0.,1.);
        float soft=smoothstep(0.45,0.85,fbm(pw*2.2-flow*t*0.3));
        float foam=clamp(mask*(lace*0.6+soft*0.35+0.1)*(0.55+0.45*brk),0.,1.)*0.85; foam=max(foam,lace*(0.08+0.16*uFlow)*(1.-tn)*calm);
        col=mix(col,uFoam*lv*1.05,foam);
        vec2 dq=(p-flow*t*0.55)*2.2; vec2 dc=floor(dq); vec2 df=fract(dq)-hash2(dc+1.7); float deb=(1.-smoothstep(0.025,0.07,length(df*vec2(1.,1.7))))*step(0.94,hash1(dc))*near*calm;
        col=mix(col,vec3(0.06,0.045,0.02)*lv,deb*0.85);
        float a=clamp(mix(0.5,0.97,1.-exp(-depth*8.0))+F*0.25+foam*0.6,0.,1.)*smoothstep(0.0,0.012,depth);
        gl_FragColor=vec4(col,a);` + OUT + `}` });
  const mesh = new THREE.Mesh(g, m); mesh.frustumCulled = false; mesh.renderOrder = 10; world.add(mesh); return mesh;
})();
/* 단면 보기: 자른 면의 물 */
(function () {
  const xs = samples(XW0, XW1, 0.5, KEYS); const pos = [], gnd = [], top = [], idx = [];
  xs.forEach((x, i) => { const y = roadY(x); pos.push(x, y, ZW + 0.014, x, y, ZW + 0.014); gnd.push(y, y); top.push(0, 1); if (i < xs.length - 1) { const k = i * 2; idx.push(k, k + 2, k + 1, k + 1, k + 2, k + 3); } });
  const g = new THREE.BufferGeometry(); g.setAttribute("position", new THREE.Float32BufferAttribute(pos, 3)); g.setAttribute("ground", new THREE.Float32BufferAttribute(gnd, 1)); g.setAttribute("top", new THREE.Float32BufferAttribute(top, 1)); g.setIndex(idx);
  const m = new THREE.ShaderMaterial({ uniforms: U, transparent: true, depthWrite: false, side: THREE.DoubleSide,
    vertexShader: WV + `attribute float ground; attribute float top; varying vec3 vW; varying float vG;
      void main(){ vec3 p=position; float inBox=step(uBx0,p.x)*step(p.x,uBx1); float lid=inBox>0.5?min(uLevel,uSB):uLevel; p.y=mix(ground,max(ground,lid+uAmp),top); vG=ground; vec4 wp=modelMatrix*vec4(p,1.); vW=wp.xyz; gl_Position=projectionMatrix*viewMatrix*wp; }`,
    fragmentShader: WV + `varying vec3 vW; varying float vG;
      void main(){ float depth=uLevel-vG; if(depth<=0.0) discard; vec2 g; float ys=uLevel+waves(vec2(vW.x,uZW-0.2)*1.3,uT,g)*uAmp*0.6; float inBox=step(uBx0,vW.x)*step(vW.x,uBx1);
        if(inBox>0.5) ys=min(ys,uSB); float below=ys-vW.y; if(below<0.) discard;
        float dd=1.0-exp(-below*0.9); vec3 col=mix(uMudS*1.05,uMudD*0.75,dd)*mix(uDay,mix(0.5,0.85,uOpen),inBox);
        float sus=fbm(vec2(vW.x*0.6-uT*(0.3+0.8*uFlow),vW.y*1.3)); col*=0.9+0.2*sus;
        vec2 bq=vec2(vW.x*3.0,vW.y*3.0-uT*(0.6+1.6*uFlow)); vec2 bw=worley2(bq); float bub=(1.-smoothstep(0.03,0.075,bw.x))*step(0.6,hash1(floor(bq)+3.1))*exp(-below*1.2)*(0.2+1.0*uFlow);
        col=mix(col,uFoam*0.9,clamp(bub,0.,1.)*0.6);
        float men=1.-smoothstep(0.,0.05+0.1*uFlow,below); col=mix(col,uFoam*mix(uDay,0.6,inBox),men*0.7);
        gl_FragColor=vec4(col,max(mix(0.78,0.95,dd),men));` + OUT + `}` });
  const mesh = new THREE.Mesh(g, m); mesh.frustumCulled = false; mesh.renderOrder = 11; secG.add(mesh);
})();
/* 경사로를 타고 흘러드는 물살(물이 오를 때) */
(function () {
  const segs = [[XW0 + 2, G.bx0 + 1.5], [G.bx1 - 1.5, XW1 - 2]], nz = 16; const pos = [], idx = []; let base = 0;
  segs.forEach(([a, b]) => { const xs = samples(a, b, 0.6, KEYS); xs.forEach((x, i) => { for (let j = 0; j <= nz; j++) { const z = -ZW + 0.25 + (j / nz) * (2 * ZW - 0.5); pos.push(x, roadY(x) + 0.03, z); if (i < xs.length - 1 && j < nz) { const k = base + i * (nz + 1) + j, k2 = k + nz + 1; idx.push(k, k + 1, k2, k + 1, k2 + 1, k2); } } }); base += xs.length * (nz + 1); });
  const g = new THREE.BufferGeometry(); g.setAttribute("position", new THREE.Float32BufferAttribute(pos, 3)); g.setIndex(idx);
  const m = new THREE.ShaderMaterial({ uniforms: U, transparent: true, depthWrite: false,
    vertexShader: WV + `varying vec3 vW; void main(){ vec4 wp=modelMatrix*vec4(position,1.); wp.y+=sin(wp.x*1.7-uT*9.+wp.z*0.8)*0.02*uInflow; vW=wp.xyz; gl_Position=projectionMatrix*viewMatrix*wp; }`,
    fragmentShader: WV + `varying vec3 vW;
      void main(){ if(uInflow<0.01) discard; if(vW.y<uLevel-0.02) discard;
        float dirx=vW.x<(uBx0+uBx1)*0.5?1.0:-1.0; float sp=4.5; vec2 q=vec2(vW.x*0.2-dirx*uT*sp*0.2,vW.z*1.5);
        float s=fbm(q)+0.5*fbm(vec2(vW.x*0.55-dirx*uT*sp*0.55,vW.z*4.)+3.1); float streak=smoothstep(0.62,1.25,s);
        float edge=1.-smoothstep(0.0,1.2,uZW-abs(vW.z)); float gut=0.35+0.65*edge;
        float dist=length(cameraPosition-vW); float near=1.-smoothstep(20.,110.,dist);
        vec2 w=worley2(vec2(vW.x*1.1-dirx*uT*sp*0.9,vW.z*1.8)); float lace=(1.-smoothstep(0.02,0.14,w.y-w.x))*near;
        vec3 col=mix(uMudS*uDay*1.1,uFoam*uDay,clamp(streak*0.6+lace*0.45,0.,1.));
        float a=uInflow*gut*(0.18+0.5*streak+0.35*lace);
        gl_FragColor=vec4(col,clamp(a,0.,0.9));` + OUT + `}` });
  const mesh = new THREE.Mesh(g, m); mesh.frustumCulled = false; mesh.renderOrder = 9; world.add(mesh);
})();
/* 비 */
const rain = (function () {
  const n = 11000, pos = new Float32Array(n * 6), seed = new Float32Array(n * 2), end = new Float32Array(n * 2); const r = rnd(29);
  for (let i = 0; i < n; i++) { const x = r(), y = r(), z = r(), s = r(); for (let k = 0; k < 2; k++) { pos.set([x, y, z], (i * 2 + k) * 3); seed[i * 2 + k] = s; end[i * 2 + k] = k; } }
  const g = new THREE.BufferGeometry(); g.setAttribute("position", new THREE.BufferAttribute(pos, 3)); g.setAttribute("seed", new THREE.BufferAttribute(seed, 1)); g.setAttribute("endp", new THREE.BufferAttribute(end, 1));
  const RU = { uT: U.uT, uRain: U.uRain, uDay: U.uDay, uBx0: U.uBx0, uBx1: U.uBx1, uZR: U.uZR, uC: { value: new THREE.Vector3() }, uS: { value: new THREE.Vector3(70, 34, 70) } };
  const m = new THREE.ShaderMaterial({ uniforms: RU, transparent: true, depthWrite: false,
    vertexShader: `uniform float uT,uRain,uBx0,uBx1,uZR; uniform vec3 uC,uS; attribute float seed; attribute float endp; varying float vA;
      void main(){ vec3 p=position; float sp=16.+seed*7.; p.y=fract(p.y-uT*sp/uS.y); vec3 w=uC+(p-.5)*uS; w.y=uC.y-uS.y*.5+p.y*uS.y; w.y+=endp*(0.85+0.75*uRain); w.x-=endp*(0.10+0.12*uRain);    /* 센 비일수록 빗줄기가 길고 비스듬하게 */
        float inside=step(uBx0,w.x)*step(w.x,uBx1)*step(w.y,0.4)*step(abs(w.z),uZR);
        vA=step(seed,uRain)*(1.-inside)*(endp>.5?0.:1.)*(0.8+0.35*uRain); gl_Position=projectionMatrix*viewMatrix*vec4(w,1.); }`,
    fragmentShader: `uniform float uDay; varying float vA; void main(){ if(vA<.01) discard; gl_FragColor=vec4(vec3(.88,.92,.97)*(0.6+0.4*uDay),.62*vA); }` });
  const l = new THREE.LineSegments(g, m); l.frustumCulled = false; l.renderOrder = 20; scene.add(l); return { U: RU };
})();

/* ================= 자동차: 직접 설계한 일반형 차체(세단·SUV·해치백) — 특정 차종·상표·로고 없음 ================= */
function spl(tab, x) { const n = tab.length; if (x <= tab[0][0]) return tab[0][1]; if (x >= tab[n - 1][0]) return tab[n - 1][1]; let i = 1; while (x > tab[i][0]) i++;
  const t = (x - tab[i - 1][0]) / (tab[i][0] - tab[i - 1][0]), p0 = tab[Math.max(0, i - 2)][1], p1 = tab[i - 1][1], p2 = tab[i][1], p3 = tab[Math.min(n - 1, i + 1)][1];
  return 0.5 * (2 * p1 + (-p0 + p2) * t + (2 * p0 - 5 * p1 + 4 * p2 - p3) * t * t + (-p0 + 3 * p1 - 3 * p2 + p3) * t * t * t); }
/* 단면(둥근 사각) 을 앞뒤로 이어 붙여 매끈한 차체를 만듦 */
function loftGeo(sts, n, pTop, pBot, grpFn, caps) {
  const pos = [], uv = [], g0 = [], g1 = [];
  sts.forEach((s) => { const yc = (s.yb + s.yt) / 2, hh = Math.max(0.002, (s.yt - s.yb) / 2);
    for (let k = 0; k <= n; k++) { const th = -Math.PI / 2 + (k / n) * Math.PI * 2, cs = Math.cos(th), sn = Math.sin(th), p = sn > 0 ? pTop : pBot;
      const ez = Math.sign(cs) * Math.pow(Math.abs(cs), 2 / p), ey = Math.sign(sn) * Math.pow(Math.abs(sn), 2 / p), wz = s.wt != null ? lerp(s.w, s.wt, (ey + 1) / 2) : s.w;
      pos.push(s.x, yc + hh * ey, wz * ez); uv.push((s.x + 2.5) / 5, k / n); } });
  for (let i = 0; i < sts.length - 1; i++) for (let k = 0; k < n; k++) { const a = i * (n + 1) + k, b = a + n + 1; (grpFn && grpFn((sts[i].x + sts[i + 1].x) / 2, (k + 0.5) / n) ? g1 : g0).push(a, b, a + 1, a + 1, b, b + 1); }
  const cap = (si, front) => { const s = sts[si], c0 = pos.length / 3; pos.push(s.x, (s.yb + s.yt) / 2, 0); uv.push((s.x + 2.5) / 5, 0.5); const r0 = pos.length / 3;
    for (let k = 0; k <= n; k++) { const j = (si * (n + 1) + k) * 3; pos.push(pos[j], pos[j + 1], pos[j + 2]); uv.push((s.x + 2.5) / 5, k / n); }
    for (let k = 0; k < n; k++) front ? g0.push(c0, r0 + k + 1, r0 + k) : g0.push(c0, r0 + k, r0 + k + 1); };
  if (caps) { cap(0, false); cap(sts.length - 1, true); }
  const g = new THREE.BufferGeometry(); g.setAttribute("position", new THREE.Float32BufferAttribute(pos, 3)); g.setAttribute("uv", new THREE.Float32BufferAttribute(uv, 2));
  g.setIndex(g0.concat(g1)); g.addGroup(0, g0.length, 0); g.addGroup(g0.length, g1.length, 1); g.computeVertexNormals(); return g;
}
const CAR_TYPES = [
  { name: "sedan", L: [-2.40, 2.36], wx: [-1.40, 1.42], wr: 0.33, arch: 0.41, track: 0.79,
    w: [[-2.42, 0.60], [-2.34, 0.76], [-2.2, 0.86], [-1.9, 0.895], [-1.0, 0.91], [0.6, 0.91], [1.6, 0.895], [2.1, 0.85], [2.3, 0.75], [2.38, 0.6]],
    yb: [[-2.42, 0.48], [-2.3, 0.36], [-2.0, 0.27], [-1.2, 0.24], [1.2, 0.24], [2.0, 0.28], [2.3, 0.36], [2.38, 0.44]],
    yt: [[-2.42, 0.78], [-2.36, 0.9], [-2.2, 0.965], [-1.9, 0.985], [-1.2, 0.99], [0.4, 0.985], [1.1, 0.955], [1.7, 0.89], [2.15, 0.8], [2.32, 0.7], [2.38, 0.6]],
    cab: { x: [[-1.95, 0.95], [-1.75, 1.07], [-1.45, 1.24], [-1.1, 1.37], [-0.6, 1.43], [-0.1, 1.445], [0.3, 1.42], [0.62, 1.3], [0.88, 1.13], [1.08, 1.0], [1.16, 0.95]], w: 0.86, wt: 0.68, yb: 0.93, roof: [-1.12, 0.38] } },
  { name: "suv", L: [-2.32, 2.30], wx: [-1.38, 1.40], wr: 0.36, arch: 0.45, track: 0.81,
    w: [[-2.34, 0.66], [-2.26, 0.82], [-2.0, 0.9], [-1.0, 0.925], [0.6, 0.925], [1.7, 0.91], [2.15, 0.86], [2.28, 0.76], [2.32, 0.62]],
    yb: [[-2.34, 0.56], [-2.2, 0.4], [-1.9, 0.31], [-1.2, 0.3], [1.2, 0.3], [1.9, 0.33], [2.2, 0.4], [2.32, 0.5]],
    yt: [[-2.34, 0.95], [-2.28, 1.06], [-2.1, 1.1], [-1.2, 1.11], [0.4, 1.105], [1.1, 1.08], [1.7, 1.03], [2.1, 0.97], [2.26, 0.88], [2.32, 0.78]],
    cab: { x: [[-2.24, 1.08], [-2.16, 1.4], [-1.9, 1.63], [-1.4, 1.7], [-0.4, 1.72], [0.3, 1.7], [0.7, 1.56], [1.0, 1.32], [1.2, 1.14], [1.28, 1.08]], w: 0.88, wt: 0.74, yb: 1.06, roof: [-1.98, 0.52] } },
  { name: "hatch", L: [-2.05, 2.08], wx: [-1.30, 1.25], wr: 0.315, arch: 0.39, track: 0.77,
    w: [[-2.07, 0.64], [-1.98, 0.8], [-1.8, 0.87], [-1.0, 0.89], [0.6, 0.89], [1.5, 0.87], [1.9, 0.82], [2.04, 0.72], [2.09, 0.58]],
    yb: [[-2.07, 0.46], [-1.95, 0.34], [-1.7, 0.26], [-1.0, 0.23], [1.0, 0.23], [1.7, 0.27], [2.0, 0.35], [2.08, 0.42]],
    yt: [[-2.07, 0.86], [-2.0, 0.95], [-1.8, 0.99], [-1.0, 1.0], [0.4, 0.995], [1.0, 0.97], [1.5, 0.91], [1.9, 0.82], [2.05, 0.7], [2.09, 0.6]],
    cab: { x: [[-1.99, 0.98], [-1.95, 1.22], [-1.8, 1.4], [-1.4, 1.47], [-0.6, 1.49], [0.0, 1.47], [0.45, 1.36], [0.75, 1.18], [0.95, 1.02], [1.03, 0.98]], w: 0.85, wt: 0.7, yb: 0.95, roof: [-1.74, 0.18] } },
];
const CARS = CAR_TYPES.map((t0) => {
  const xs = []; for (let x = t0.L[0]; x <= t0.L[1] + 1e-6; x += 0.08) xs.push(x); t0.wx.forEach((w) => { for (let d = -t0.arch; d <= t0.arch + 1e-6; d += 0.055) xs.push(w + d); });
  xs.push(t0.L[1]); xs.sort((a, b) => a - b); const ux = xs.filter((x, i) => i === 0 || x - xs[i - 1] > 0.006);
  const sts = ux.map((x) => { let yb = spl(t0.yb, x); t0.wx.forEach((w) => { const dx = x - w; if (Math.abs(dx) < t0.arch) yb = Math.max(yb, t0.wr + Math.sqrt(t0.arch * t0.arch - dx * dx)); }); return { x, w: spl(t0.w, x), yb, yt: spl(t0.yt, x) }; });
  const body = loftGeo(sts, 18, 2.6, 5.0, null, true);
  const cx = t0.cab.x, cs = []; for (let x = cx[0][0]; x <= cx[cx.length - 1][0] + 1e-6; x += 0.075) { const e = Math.min(1, Math.min(x - cx[0][0], cx[cx.length - 1][0] - x) / 0.35); cs.push({ x, yb: t0.cab.yb, yt: spl(cx, x), w: t0.cab.w * (0.93 + 0.07 * e), wt: t0.cab.wt * (0.88 + 0.12 * e) }); }
  const cabin = loftGeo(cs, 14, 3.4, 8, (x, v) => v > 0.35 && v < 0.65 && x > t0.cab.roof[0] && x < t0.cab.roof[1], false);
  return { t: t0, body, cabin };
});
/* 차 한 대에 쓰는 무늬를 한 장에: 위 = 차체 이음선, 왼쪽 아래 = 휠, 가운데 아래 = 그릴 */
T.car = (function () { const W = 1024, H = 512, [c, x] = C(W, H); x.fillStyle = "#ffffff"; x.fillRect(0, 0, W, H);
  const ux = (X) => ((X + 2.5) / 5) * W, vy = (v) => 256 * (1 - v);
  [[0.1, 0.4], [0.6, 0.9]].forEach(([v0, v1], s) => { x.fillStyle = "rgba(0,0,0,.6)"; [1.0, -0.12, -1.18].forEach((X) => x.fillRect(ux(X) - 1, vy(v1), 2, vy(v0) - vy(v1)));
    x.fillStyle = "rgba(0,0,0,.42)"; [0.32, -0.82].forEach((X) => x.fillRect(ux(X) - 10, vy(s ? 0.655 : 0.345) - 3, 20, 5)); });
  x.fillStyle = "rgba(24,24,26,.92)"; x.fillRect(0, vy(0.13), W, vy(0.05) - vy(0.13)); x.fillRect(0, vy(0.95), W, vy(0.87) - vy(0.95));
  x.save(); x.translate(0, 256); x.fillStyle = "#141518"; x.fillRect(0, 0, 256, 256); x.fillStyle = "#c9cdd2"; x.beginPath(); x.arc(128, 128, 126, 0, 7); x.fill(); x.fillStyle = "#18191c"; x.beginPath(); x.arc(128, 128, 110, 0, 7); x.fill();
  for (let i = 0; i < 5; i++) { x.save(); x.translate(128, 128); x.rotate((i * 2 * Math.PI) / 5); const g = x.createLinearGradient(-20, 0, 20, 0); g.addColorStop(0, "#9ea3a9"); g.addColorStop(0.5, "#e3e6e9"); g.addColorStop(1, "#8e9399"); x.fillStyle = g; x.beginPath(); x.moveTo(-14, -20); x.lineTo(-22, -110); x.lineTo(22, -110); x.lineTo(14, -20); x.fill(); x.restore(); }
  x.fillStyle = "#cfd3d7"; x.beginPath(); x.arc(128, 128, 30, 0, 7); x.fill(); x.fillStyle = "#7c8187"; x.beginPath(); x.arc(128, 128, 12, 0, 7); x.fill(); x.restore();
  x.fillStyle = "#0d0e10"; x.fillRect(256, 448, 512, 64); x.fillStyle = "#2c2f33"; for (let i = 0; i < 64; i++) for (let j = 0; j < 8; j++) x.fillRect(256 + i * 8 + (j % 2) * 4, 448 + j * 8 + 2, 5, 4);
  return toTex(c); })();
T.blob = (function () { const [c, x] = C(128, 128); const g = x.createRadialGradient(64, 64, 6, 64, 64, 64); g.addColorStop(0, "rgba(0,0,0,.7)"); g.addColorStop(0.5, "rgba(0,0,0,.42)"); g.addColorStop(1, "rgba(0,0,0,0)"); x.fillStyle = g; x.fillRect(0, 0, 128, 128); const t = toTex(c); t.encoding = THREE.LinearEncoding; return t; })();
const UVW = () => [0.9, 0.25], UVP = (u, v) => [u, 0.5 + 0.5 * v], UVR = (u, v) => [0.25 * u, 0.5 * v], UVG = (u, v) => [0.25 + 0.5 * u, 0.125 * v];
/* 부품을 한 덩어리로 합침(차 한 대 = 그리기 1번). 부품별 색·거칠기·금속감은 꼭짓점 값으로 */
function mergeParts(parts) {
  const P = [], NN = [], UV = [], CO = [], RM = [], v = new THREE.Vector3(), nm = new THREE.Matrix3();
  parts.forEach((pt) => { const g = pt.geo.index ? pt.geo.toNonIndexed() : pt.geo, pos = g.attributes.position, nor = g.attributes.normal, uv = g.attributes.uv; nm.getNormalMatrix(pt.m);
    const grpOf = (i) => { if (!pt.grp) return 0; for (const gr of g.groups) if (i >= gr.start && i < gr.start + gr.count) return gr.materialIndex; return 0; };
    for (let i = 0; i < pos.count; i++) { const sp = pt.grp ? pt.grp[grpOf(i)] : pt; v.fromBufferAttribute(pos, i).applyMatrix4(pt.m); P.push(v.x, v.y, v.z); v.fromBufferAttribute(nor, i).applyMatrix3(nm).normalize(); NN.push(v.x, v.y, v.z);
      const t = sp.uv(uv ? uv.getX(i) : 0.5, uv ? uv.getY(i) : 0.5); UV.push(t[0], t[1]); CO.push(sp.col[0], sp.col[1], sp.col[2], sp.paint ? 1 : 0); RM.push(sp.rough, sp.metal); } });
  const g = new THREE.BufferGeometry(); g.setAttribute("position", new THREE.Float32BufferAttribute(P, 3)); g.setAttribute("normal", new THREE.Float32BufferAttribute(NN, 3)); g.setAttribute("uv", new THREE.Float32BufferAttribute(UV, 2));
  g.setAttribute("aCol", new THREE.Float32BufferAttribute(CO, 4)); g.setAttribute("aRM", new THREE.Float32BufferAttribute(RM, 2)); g.computeBoundingSphere(); return g;
}
const MAT = (o) => new THREE.Matrix4().compose(new THREE.Vector3(o.p[0], o.p[1], o.p[2]), new THREE.Quaternion().setFromEuler(new THREE.Euler(o.r ? o.r[0] : 0, o.r ? o.r[1] : 0, o.r ? o.r[2] : 0)), new THREE.Vector3(o.s ? o.s[0] : 1, o.s ? o.s[1] : 1, o.s ? o.s[2] : 1));
const PAINTED = { col: [1, 1, 1], paint: 1, rough: 0.24, metal: 0.42, uv: UVP }, GLASS = { col: [0.03, 0.038, 0.046], paint: 0, rough: 0.04, metal: 0.15, uv: UVW },
  RUBBER = { col: [0.02, 0.02, 0.022], paint: 0, rough: 0.92, metal: 0, uv: UVW }, DARK = { col: [0.035, 0.036, 0.04], paint: 0, rough: 0.6, metal: 0.1, uv: UVW },
  RIM = { col: [1, 1, 1], paint: 0, rough: 0.32, metal: 0.75, uv: UVR }, GRILLE = { col: [1, 1, 1], paint: 0, rough: 0.55, metal: 0.3, uv: UVG }, PLATE = { col: [0.86, 0.86, 0.83], paint: 0, rough: 0.5, metal: 0, uv: UVW };
const CG = (function () { const tp = [[0.205, -0.112], [0.3, -0.112], [0.322, -0.1], [0.331, -0.07], [0.333, 0], [0.331, 0.07], [0.322, 0.1], [0.3, 0.112], [0.205, 0.112]].map(([a, b]) => new THREE.Vector2(a, b));
  const tire = new THREE.LatheGeometry(tp, 12); tire.rotateX(Math.PI / 2); return { tire, rim: new THREE.CircleGeometry(0.21, 16), box: new THREE.BoxGeometry(1, 1, 1), plane: new THREE.PlaneGeometry(1, 1) }; })();
const CARGEO = CARS.map((ct) => { const t0 = ct.t, ws = t0.wr / 0.333, parts = [{ geo: ct.body, m: new THREE.Matrix4(), ...PAINTED }, { geo: ct.cabin, m: new THREE.Matrix4(), grp: [GLASS, PAINTED] }];
  t0.wx.forEach((wx) => [-1, 1].forEach((s) => { parts.push({ geo: CG.tire, m: MAT({ p: [wx, t0.wr, s * t0.track], s: [ws, ws, ws] }), ...RUBBER });
    parts.push({ geo: CG.rim, m: MAT({ p: [wx, t0.wr, s * (t0.track + 0.1 * ws)], r: [0, s > 0 ? 0 : Math.PI, 0], s: [ws, ws, ws] }), ...RIM }); }));
  const xf = t0.L[1], xr = t0.L[0], cxF = t0.cab.x[t0.cab.x.length - 1][0];
  for (const s of [-1, 1]) { parts.push({ geo: CG.box, m: MAT({ p: [cxF - 0.22, t0.cab.yb + 0.09, s * (t0.cab.w + 0.09)], s: [0.17, 0.09, 0.07] }), ...PAINTED }); parts.push({ geo: CG.box, m: MAT({ p: [cxF - 0.2, t0.cab.yb + 0.06, s * (t0.cab.w + 0.04)], s: [0.05, 0.03, 0.06] }), ...DARK }); }
  parts.push({ geo: CG.plane, m: MAT({ p: [xf + 0.01, 0.43, 0], r: [0, Math.PI / 2, 0], s: [0.95, 0.17, 1] }), ...GRILLE });
  parts.push({ geo: CG.box, m: MAT({ p: [xf + 0.02, 0.33, 0], s: [0.02, 0.11, 0.5] }), ...PLATE }); parts.push({ geo: CG.box, m: MAT({ p: [xr - 0.01, 0.6, 0], s: [0.02, 0.11, 0.5] }), ...PLATE });
  const yh = spl(t0.yt, xf - 0.12) - 0.07, zh = spl(t0.w, xf - 0.12) - 0.2, yr = spl(t0.yt, xr + 0.1) - 0.07, zr = spl(t0.w, xr + 0.1) - 0.22;
  const lamp = (list) => mergeParts(list.map((o) => ({ geo: CG.box, m: MAT(o), ...DARK })));
  return { geo: mergeParts(parts), head: lamp([-1, 1].map((s) => ({ p: [xf - 0.1, yh, s * zh], r: [0, -s * 0.28, 0], s: [0.1, 0.085, 0.42] }))),
    tail: lamp([-1, 1].map((s) => ({ p: [xr + 0.07, yr, s * zr], r: [0, s * 0.32, 0], s: [0.08, 0.09, 0.46] })).concat([{ p: [xr + 0.04, yr + 0.02, 0], s: [0.05, 0.04, 1.0] }])),
    glow: [[xr - 0.12, yr, -zr], [xr - 0.12, yr, zr], [xf + 0.15, yh, -zh], [xf + 0.15, yh, zh]], len: xf - xr, mid: (xf + xr) / 2 }; });
function carMat(color) {
  const m = inj(new THREE.MeshStandardMaterial({ color, map: T.car, roughness: 0.3, metalness: 0.4, envMapIntensity: 1.3 }), "car"), f = m.onBeforeCompile;
  m.onBeforeCompile = (sh) => { f(sh);
    sh.vertexShader = "attribute vec4 aCol; attribute vec2 aRM; varying vec4 vCol; varying vec2 vRM;\n" + sh.vertexShader.replace("#include <begin_vertex>", "#include <begin_vertex>\n  vCol = aCol; vRM = aRM;");
    sh.fragmentShader = "varying vec4 vCol; varying vec2 vRM;\n" + sh.fragmentShader.replace("#include <map_fragment>", `#ifdef USE_MAP
  vec4 texelColor = texture2D( map, vUv ); texelColor = mapTexelToLinear( texelColor ); diffuseColor.rgb = mix( vCol.rgb, diffuse, vCol.a ) * texelColor.rgb;
#endif`).replace("#include <roughnessmap_fragment>", "#include <roughnessmap_fragment>\n  roughnessFactor = vRM.x;").replace("#include <metalnessmap_fragment>", "#include <metalnessmap_fragment>\n  metalnessFactor = vRM.y;"); };
  m.customProgramCacheKey = () => "jg2-carm"; return m;
}
const BLOBM = new THREE.MeshBasicMaterial({ map: T.blob, color: 0x000000, transparent: true, depthWrite: false, opacity: 0.85 });
const PAINT = [0xf2f2ef, 0x1b1d20, 0xa9aeb4, 0xf2f2ef, 0x4a4f56, 0x23355a, 0xe9e8e4, 0x1b1d20, 0x7d838a, 0x8e1b1b, 0xf2f2ef, 0x334a3d, 0xc8b89e, 0x5d6066];
const TYPE_SEQ = [0, 1, 0, 2, 1, 0, 1, 2];
function makeCar(i) {
  const cg = CARGEO[TYPE_SEQ[i % TYPE_SEQ.length]], g = new THREE.Group(), b = new THREE.Group(); g.add(b);
  const body = new THREE.Mesh(cg.geo, carMat(PAINT[i % PAINT.length])); body.castShadow = true; body.receiveShadow = true; b.add(body);
  const tailM = new THREE.MeshBasicMaterial({ color: 0x7a0b0b, toneMapped: false }), headM = new THREE.MeshBasicMaterial({ color: 0xfff4dc, toneMapped: false });
  b.add(new THREE.Mesh(cg.tail, tailM)); b.add(new THREE.Mesh(cg.head, headM));
  const gg = new THREE.BufferGeometry(); gg.setAttribute("position", new THREE.Float32BufferAttribute([].concat(...cg.glow), 3)); gg.setAttribute("color", new THREE.Float32BufferAttribute(new Array(12).fill(0), 3));
  const glow = new THREE.Points(gg, new THREE.PointsMaterial({ map: T.glow, size: 1.25, vertexColors: true, transparent: true, depthWrite: false, blending: THREE.AdditiveBlending, sizeAttenuation: true })); b.add(glow);
  const bl = new THREE.Mesh(CG.plane, BLOBM); bl.rotation.x = -Math.PI / 2; bl.scale.set(cg.len + 0.9, 2.5, 1); bl.position.set(cg.mid, 0.02, 0); bl.renderOrder = 1; b.add(bl);
  g.visible = false; world.add(g);
  return { g, b, wheels: [], tailM, headM, glow: gg.attributes.color, x: 0, v: 0, vmax: 12, lane: null, on: false, haz: false, brake: 0, cross: false };
}
const LANES = TWIN ? [{ z: MW / 2 + BW * 0.27, dir: 1 }, { z: MW / 2 + BW * 0.73, dir: 1 }, { z: -(MW / 2 + BW * 0.27), dir: -1 }, { z: -(MW / 2 + BW * 0.73), dir: -1 }]
  : [{ z: BW * 0.25, dir: 1 }, { z: -BW * 0.25, dir: -1 }];
LANES.forEach((l, i) => { l.t = 1 + i * 1.7; });
const POOL = []; for (let i = 0; i < 26; i++) POOL.push(makeCar(i));
const CROSS = []; { const xl = [XA + XRW * 0.2, XA + XRW * 0.38, XA + XRW * 0.62, XA + XRW * 0.8]; for (let i = 0; i < 4; i++) { const c = makeCar(i + 3); c.cross = true; c.on = true; c.g.visible = true; c.lx = xl[i]; c.dir = i < 2 ? -1 : 1; c.zz = (i * 97) % 200 - 100; c.v = 10 + i; CROSS.push(c); } }
function spawn(lane, x) { const c = POOL.find((k) => !k.on); if (!c) return null; c.on = true; c.g.visible = true; c.lane = lane; c.x = x; c.vmax = 10.5 + Math.random() * 3.5; c.v = c.vmax; c.haz = false; return c; }
(function seed() { const r = rnd(41); LANES.forEach((l) => { let x = l.dir > 0 ? G.bx0 - 150 + r() * 20 : G.bx1 + 120 - r() * 20; for (let k = 0; k < 6; k++) { spawn(l, x); x += l.dir * (26 + r() * 30); } }); })();
function placeCar(c, x, z, dir, y0) { const y = y0 != null ? y0 : roadY(x); const sl = (roadY(x + 0.6) - roadY(x - 0.6)) / 1.2; c.g.position.set(x, y, z); c.g.rotation.y = dir > 0 ? 0 : Math.PI; c.b.rotation.z = Math.atan(sl * dir); }
function carLights(c, t) {
  const blink = c.haz && Math.sin(t * 9.4) > 0, tail = c.haz ? (blink ? 1 : 0.25) : c.brake > 0.2 ? 1 : 0.45;
  c.tailM.color.setRGB(0.5 + 0.5 * tail, 0.05 + (blink ? 0.14 : 0), 0.03);
  const head = c.haz ? (blink ? 0.9 : 0.12) : (0.3 + 0.6 * S.over) * 0.8, tI = 0.12 + 0.75 * tail;
  const tc = blink ? [1, 0.55, 0.08] : [1, 0.12, 0.06], hc = blink ? [1, 0.62, 0.15] : [1, 0.94, 0.8], a = c.glow.array;
  for (let k = 0; k < 2; k++) { a[k * 3] = tc[0] * tI; a[k * 3 + 1] = tc[1] * tI; a[k * 3 + 2] = tc[2] * tI; }
  for (let k = 2; k < 4; k++) { a[k * 3] = hc[0] * head; a[k * 3 + 1] = hc[1] * head; a[k * 3 + 2] = hc[2] * head; }
  c.glow.needsUpdate = true; c.headM.color.setRGB(1, blink ? 0.69 : 0.96, blink ? 0.19 : 0.86);
}
function traffic(dt, t) {
  const ctrl = S.ctrl;
  const xe1 = S.dep > 0.002 ? Math.min(G.bx0, (G.D - S.dep) / G.si) : G.bx0, xe2 = S.dep > 0.002 ? Math.max(G.bx1, G.bx1 + S.dep / G.so) : G.bx1;
  if (ctrl && !S.ctrlWas) POOL.forEach((c) => { if (c.on && c.x > xe1 - 3 && c.x < xe2 + 3) { c.on = false; c.g.visible = false; } });   /* 통제 시작: 물 구간 안 차는 치움 */
  S.ctrlWas = ctrl;
  LANES.forEach((l) => {
    const cs = POOL.filter((c) => c.on && c.lane === l).sort((a, b) => l.dir * (b.x - a.x));
    const xs = l.dir > 0 ? xe1 - 9 : xe2 + 9, xw = l.dir > 0 ? xe1 : xe2;
    cs.forEach((c, i) => {
      let va = c.vmax;
      if (ctrl) { const toS = l.dir * (xs - c.x), toW = l.dir * (xw - c.x);
        if (toS > -0.5) va = Math.min(va, Math.sqrt(2 * 3.2 * Math.max(0, toS)));
        else if (toW > 1.5) va = Math.min(va, Math.sqrt(2 * 7.5 * Math.max(0, toW - 3))); }
      if (i > 0) { const gap = l.dir * (cs[i - 1].x - c.x) - 5.6; va = Math.min(va, Math.sqrt(2 * 4 * Math.max(0, gap - 1.8))); }
      const v0 = c.v; c.v = va < c.v ? Math.max(va, c.v - 9 * dt) : Math.min(va, c.v + 2.2 * dt); c.brake = lerp(c.brake, c.v < v0 - 0.01 || c.v < 0.3 ? 1 : 0, 1 - Math.exp(-dt * 8));
      c.x += l.dir * c.v * dt; c.haz = ctrl && c.v < 1.0 && l.dir * (xw - c.x) > 0;
      placeCar(c, c.x, l.z, l.dir); c.g.visible = Math.abs(c.x - camera.position.x) < 170; if (c.g.visible) carLights(c, t, dt);
      if ((l.dir > 0 && c.x > X1 - 8) || (l.dir < 0 && c.x < X0 + 8)) { c.on = false; c.g.visible = false; }
    });
    l.t -= dt;
    if (l.t <= 0) { l.t = 2.2 + Math.random() * 3.6; const sx = l.dir > 0 ? X0 + 10 : X1 - 10; const last = cs[cs.length - 1];
      const room = !last || l.dir * (last.x - sx) > 16; const ok = !ctrl || (l.dir > 0 ? sx < xs - 20 : sx > xs + 20); if (room && ok) spawn(l, sx); }
  });
  CROSS.forEach((c) => { c.zz += c.dir * c.v * dt; if (c.zz > ZF - 30) c.zz = -ZF + 30; if (c.zz < -ZF + 30) c.zz = ZF - 30;
    c.g.position.set(c.lx, 0.15, c.zz); c.g.rotation.y = c.dir > 0 ? -Math.PI / 2 : Math.PI / 2; c.b.rotation.z = 0; c.wheels.forEach((w) => { w.rotation.z -= (c.v * dt) / 0.34; }); c.haz = false; c.brake = 0; carLights(c, t, dt);
    c.g.visible = !(S.view === "sec" && c.zz > ZW); });
}

/* ================= 화면 위 글자(수심 표시) · 보기 전환 단추 ================= */
const ui = document.createElement("div"); ui.style.cssText = "position:absolute;inset:0;pointer-events:none;overflow:hidden";
const lbl = document.createElement("div"); lbl.style.cssText = "position:absolute;left:0;top:0;transform:translate(8px,-50%);padding:3px 8px;border-radius:6px;background:rgba(15,34,64,.86);color:#fff;font:500 12px/1.3 Pretendard,system-ui,sans-serif;white-space:nowrap;display:none";
const vbtn = document.createElement("button"); vbtn.type = "button"; vbtn.setAttribute("aria-label", "3D 보기 바꾸기(입구·단면)"); vbtn.style.cssText = "position:absolute;right:10px;top:10px;pointer-events:auto;border:0;border-radius:8px;padding:8px 11px;background:rgba(255,255,255,.94);color:#0f2240;font:500 12px/1 Pretendard,system-ui,sans-serif;box-shadow:0 1px 4px rgba(15,34,64,.18);cursor:pointer";
ui.appendChild(lbl); if (opts.button !== false) ui.appendChild(vbtn); stageEl.appendChild(ui);
vbtn.onclick = () => goView(S.view === "gate" ? "sec" : "gate");

/* ================= 카메라 ================= */
function views() {
  const cx = G.bx0 - Math.max(21, BW * 2.5), y = roadY(cx);
  return {
    gate: { p: new THREE.Vector3(cx, Math.max(y + 5.8, 1.8), TWIN ? MW / 2 + BW * 0.62 : ZW * 0.35), t: new THREE.Vector3(G.bx0 + 6, -G.D + 1.4, TWIN ? MW / 2 + BW * 0.05 : -ZW * 0.1) },
    sec: { p: new THREE.Vector3(G.bx0 - 16, 2.2, ZW + 27), t: new THREE.Vector3(G.bx0 + 12, -G.D * 0.68, ZW - 1) },
  };
}
let camAnim = null;
function goView(k, instant) {
  if (k === "all") k = "sec"; if (k !== "sec") k = "gate"; S.view = k; const v = views()[k];
  nearG.visible = k !== "sec"; secG.visible = k === "sec"; U.uOpen.value = k === "sec" ? 1 : 0; vbtn.textContent = k === "sec" ? "입구 보기" : "단면 보기";
  if (instant) { camera.position.copy(v.p); controls.target.copy(v.t); controls.update(); return; }
  camAnim = { p0: camera.position.clone(), t0: controls.target.clone(), p1: v.p, t1: v.t, k: 0 };
}

/* ================= 날씨 ================= */
const SKYC = { top: [lin(0x5d8fd0), lin(0x5b646e)], hor: [lin(0xd2e0ec), lin(0x9ba4ac)], gnd: [lin(0x8b8f88), lin(0x5b5f5b)], cl: [lin(0xf5f7f9), lin(0x8e969e)], cld: [lin(0xb8c1ca), lin(0x4d545c)] };
const HEMI = [new THREE.Color(0xdfe9f3), new THREE.Color(0xb7bec6)];
const WETM = [M.road, M.pave];
function weather(o, wet) {
  SKY_U.uTop.value.copy(SKYC.top[0]).lerp(SKYC.top[1], o); SKY_U.uHor.value.copy(SKYC.hor[0]).lerp(SKYC.hor[1], o); SKY_U.uGnd.value.copy(SKYC.gnd[0]).lerp(SKYC.gnd[1], o);
  SKY_U.uCl.value.copy(SKYC.cl[0]).lerp(SKYC.cl[1], o); SKY_U.uClD.value.copy(SKYC.cld[0]).lerp(SKYC.cld[1], o); SKY_U.uOver.value = o;
  U.uSkyTop.value.copy(SKY_U.uTop.value); U.uSkyHor.value.copy(SKY_U.uHor.value);
  scene.fog.color.copy(SKY_U.uHor.value); scene.fog.near = lerp(170, 60, o); scene.fog.far = lerp(950, 360, o);
  sun.intensity = lerp(1.75, 0.15, o); hemi.intensity = lerp(0.8, 0.95, o); hemi.color.copy(HEMI[0]).lerp(HEMI[1], o);
  U.uSunAmt.value = 1 - clamp((o - 0.15) / 0.5, 0, 1); U.uDay.value = lerp(1.0, 0.52, o); U.uWet.value = wet;
  WETM.forEach((m) => { m.roughness = lerp(m === M.pave ? 0.92 : 0.86, 0.28, wet); m.envMapIntensity = lerp(0.6, 1.3, wet); });
  xrMat().roughness = lerp(0.85, 0.28, wet); xrMat().envMapIntensity = lerp(0.6, 1.3, wet);
  const lampOn = clamp((o - 0.45) / 0.3, 0, 1); if (STREET.pts) STREET.pts.material.opacity = lampOn * 0.9; M.lampOff.emissive.setRGB(1.0 * lampOn, 0.88 * lampOn, 0.65 * lampOn);
  renderer.toneMappingExposure = lerp(1.0, 1.12, o);
  makeEnv(o);
}
function xrMat() { return XRM.m; }

/* ================= 구동 ================= */
const S = { dep: 0, tgt: 0, rain: 0, flow: 0, inflow: 0, max: 0, over: -1, paused: false, dead: false, ctrl: false, flash: 0, nextFlash: 4, view: "gate", blink: 0 };
let last = performance.now(), prevDep = 0, pAcc = 0, pN = 0, pr = DPRMAX;
function resize() { const w = canvas.clientWidth || stageEl.clientWidth || 300, h = canvas.clientHeight || stageEl.clientHeight || 220; renderer.setSize(w, h, false); camera.aspect = w / h; camera.fov = w < 700 ? 52 : 40; camera.updateProjectionMatrix(); }
function perf(dt) { pAcc += dt; pN++; if (pAcc > 2) { const ms = (pAcc / pN) * 1000; pAcc = 0; pN = 0; if (ms > 28 && pr > 0.75) { pr = Math.max(0.75, pr - 0.25); renderer.setPixelRatio(pr); resize(); } else if (ms < 14 && pr < DPRMAX) { pr = Math.min(DPRMAX, pr + 0.25); renderer.setPixelRatio(pr); resize(); } } }
const tmpV = new THREE.Vector3();
function label() {
  if (S.dep < 0.01) { lbl.style.display = "none"; return; }
  const lv = -G.D + S.dep;
  if (S.view === "sec") tmpV.set(G.bx0 + Math.min(10, G.box * 0.3), Math.min(lv, SB - 0.1), ZW + 0.05); else tmpV.set(GAUGE.p.x, Math.min(lv, -G.D + GAUGE.top), GAUGE.p.z);
  tmpV.project(camera); if (tmpV.z > 1 || Math.abs(tmpV.x) > 1.05 || Math.abs(tmpV.y) > 1.05) { lbl.style.display = "none"; return; }
  const w = canvas.clientWidth || stageEl.clientWidth, h = canvas.clientHeight || stageEl.clientHeight; lbl.style.display = "block";
  lbl.style.left = ((tmpV.x + 1) / 2) * w + "px"; lbl.style.top = ((1 - tmpV.y) / 2) * h + "px";
  const dv = S.req != null && Math.abs(S.dep - S.tgt) < 0.002 ? S.req : S.dep;    /* 다 찼으면 자료 값 그대로(장면 높이 한계로 잘리지 않게) */
  const txt = "수심 " + (dv < 0.995 ? Math.round(dv * 100) + "cm" : dv.toFixed(2) + "m"); if (lbl.textContent !== txt) lbl.textContent = txt;
}
function frame(now) {
  if (S.dead) return;
  requestAnimationFrame(frame);
  const raw = (now - last) / 1000, dt = Math.min(0.05, raw); last = now;
  if (S.paused) return;
  /* 표시 수심: 목표를 향해 차오름(오를 때 최대 1.1 m/s, 내릴 때 2 m/s) */
  const ddt = Math.min(1.5, raw);    /* 느린 기기·숨은 탭에서도 실제 시간만큼 따라가게(표시 수심이 자료와 어긋나지 않게) */
  const diff = S.tgt - S.dep; let step = diff * (1 - Math.exp(-ddt / 0.6)); step = clamp(step, -2.0 * ddt, 1.1 * ddt); S.dep += step; if (Math.abs(diff) < 0.0005) S.dep = S.tgt;
  const vel = (S.dep - prevDep) / Math.max(ddt, 1e-3); prevDep = S.dep; S.max = Math.max(S.max * 0.9995, S.dep);
  S.flow = lerp(S.flow, clamp(Math.max(Math.abs(vel) / 0.8, S.dep > 0.2 ? 0.12 : 0), 0, 1), 1 - Math.exp(-dt * 2.5));
  S.inflow = lerp(S.inflow, vel > 0.015 && S.dep < G.D + 0.3 ? 1 : 0, 1 - Math.exp(-dt * 2));
  if (S.dep >= 0.05) S.ctrl = true; else if (S.dep < 0.03) S.ctrl = false;
  /* 날씨 */
  const oT = S.rain > 0.05 ? clamp(0.35 + S.rain / 18, 0, 1) : 0; const o = S.over < 0 ? oT : lerp(S.over, oT, 1 - Math.exp(-dt * 1.4)); S.over = o;
  weather(o, S.rain > 0.3 ? clamp(0.4 + S.rain / 10, 0, 1) : 0);
  if (S.rain >= 30) { S.nextFlash -= dt; if (S.nextFlash <= 0) { S.flash = 1; S.nextFlash = 5 + Math.random() * 9; S.flash2 = 0.18; } }
  if (S.flash2 > 0) { S.flash2 -= dt; if (S.flash2 <= 0) S.flash = Math.max(S.flash, 0.8); }
  S.flash *= Math.exp(-dt * 10); U.uFlash.value = S.flash; hemi.intensity += S.flash * 1.4;
  U.uT.value += dt; U.uLevel.value = S.dep > 0.001 ? -G.D + S.dep : -99; U.uMax.value = S.max > 0.01 ? -G.D + S.max : -99;
  U.uAmp.value = 0.022 + 0.07 * S.flow; U.uFlow.value = S.flow; U.uInflow.value = S.inflow;
  U.uRain.value = S.rain > 0.05 ? 0.12 + clamp(S.rain / 30, 0, 1) * 0.88 : 0;
  /* 전광판 */
  S.blink += dt; VMS.draw(S.ctrl ? "stop" : S.rain > 3 ? "slow" : "ok", S.ctrl ? (Math.floor(S.blink / 1.1) % 2) : 0);
  traffic(dt, U.uT.value);
  if (camAnim) { camAnim.k = Math.min(1, camAnim.k + dt / 1.1); const e = 1 - Math.pow(1 - camAnim.k, 3); camera.position.lerpVectors(camAnim.p0, camAnim.p1, e); controls.target.lerpVectors(camAnim.t0, camAnim.t1, e); if (camAnim.k >= 1) camAnim = null; }
  controls.update();
  const fw = tmpV.subVectors(controls.target, camera.position).normalize(); rain.U.uC.value.copy(camera.position).addScaledVector(fw, 22); rain.U.uC.value.y = camera.position.y + 6;
  skyDome.position.copy(camera.position);
  renderer.render(scene, camera); label(); perf(dt);
}
addEventListener("resize", resize);
if (opts.debug) window.__jg = { renderer, scene, camera, controls, M, U, S, G, POOL, LANES };
resize(); weather(0, 0); goView(opts.view === "sec" ? "sec" : "gate", true); requestAnimationFrame(frame);
return {
  set(depth, rainMm) { S.req = Math.max(0, +depth || 0); S.tgt = clamp(S.req, 0, G.D - 0.04); if (rainMm != null) S.rain = Math.max(0, +rainMm || 0); },
  jump(depth) { S.req = Math.max(0, +depth || 0); S.tgt = S.dep = prevDep = clamp(S.req, 0, G.D - 0.04); S.max = S.dep; S.ctrl = S.dep >= 0.05; },
  depth() { return S.dep; },
  pause(p) { S.paused = !!p; if (!p) last = performance.now(); },
  resize, view: goView,
  dispose() { S.dead = true; removeEventListener("resize", resize); controls.dispose(); try { ui.remove(); } catch (e) {} if (envRT) envRT.dispose(); pmrem.dispose(); renderer.dispose(); try { renderer.forceContextLoss(); } catch (e) {} },
};
};
})();
