import { Canvas, useFrame } from '@react-three/fiber';
import { Bloom, EffectComposer } from '@react-three/postprocessing';
import { useMemo, useRef } from 'react';
import * as THREE from 'three';
import type { Live } from './audio';

export type OrbState = 'off' | 'connecting' | 'listening' | 'thinking' | 'speaking';

// How the core looks in each state. Every frame eases towards these targets.
type Look = { a: THREE.Color; b: THREE.Color; amp: number; speed: number; glow: number; spin: number };
const look = (a: string, b: string, amp: number, speed: number, glow: number, spin: number): Look => ({
  a: new THREE.Color(a), b: new THREE.Color(b), amp, speed, glow, spin,
});
const LOOKS: Record<OrbState, Look> = {
  // OpenVidu Platform's teal and cyan; the brand yellow while it thinks.
  off: look('#0b2a33', '#005f78', 0.05, 0.25, 0.55, 0.15),
  connecting: look('#005f78', '#00c8f7', 0.07, 0.7, 0.75, 0.9),
  listening: look('#005f78', '#00c8f7', 0.07, 0.5, 0.95, 0.3),
  thinking: look('#a87700', '#ffcc00', 0.15, 1.8, 1.0, 1.8),
  speaking: look('#0090c0', '#c9f4ff', 0.09, 0.9, 1.15, 0.55),
};
// The user's voice: OpenVidu Meet's green, the "is speaking" colour of video calls.
const USER_COLOR = new THREE.Color('#06d362');
const ZERO: Live<number> = { current: 0 };

// Ashima Arts 3D simplex noise (MIT), the usual GLSL implementation.
const NOISE = /* glsl */ `
vec3 mod289(vec3 x){return x-floor(x*(1.0/289.0))*289.0;}
vec4 mod289(vec4 x){return x-floor(x*(1.0/289.0))*289.0;}
vec4 permute(vec4 x){return mod289(((x*34.0)+1.0)*x);}
vec4 taylorInvSqrt(vec4 r){return 1.79284291400159-0.85373472095314*r;}
float snoise(vec3 v){
  const vec2 C=vec2(1.0/6.0,1.0/3.0); const vec4 D=vec4(0.0,0.5,1.0,2.0);
  vec3 i=floor(v+dot(v,C.yyy)); vec3 x0=v-i+dot(i,C.xxx);
  vec3 g=step(x0.yzx,x0.xyz); vec3 l=1.0-g; vec3 i1=min(g.xyz,l.zxy); vec3 i2=max(g.xyz,l.zxy);
  vec3 x1=x0-i1+C.xxx; vec3 x2=x0-i2+C.yyy; vec3 x3=x0-D.yyy;
  i=mod289(i);
  vec4 p=permute(permute(permute(i.z+vec4(0.0,i1.z,i2.z,1.0))+i.y+vec4(0.0,i1.y,i2.y,1.0))+i.x+vec4(0.0,i1.x,i2.x,1.0));
  float n_=0.142857142857; vec3 ns=n_*D.wyz-D.xzx;
  vec4 j=p-49.0*floor(p*ns.z*ns.z); vec4 x_=floor(j*ns.z); vec4 y_=floor(j-7.0*x_);
  vec4 x=x_*ns.x+ns.yyyy; vec4 y=y_*ns.x+ns.yyyy; vec4 h=1.0-abs(x)-abs(y);
  vec4 b0=vec4(x.xy,y.xy); vec4 b1=vec4(x.zw,y.zw);
  vec4 s0=floor(b0)*2.0+1.0; vec4 s1=floor(b1)*2.0+1.0; vec4 sh=-step(h,vec4(0.0));
  vec4 a0=b0.xzyw+s0.xzyw*sh.xxyy; vec4 a1=b1.xzyw+s1.xzyw*sh.zzww;
  vec3 p0=vec3(a0.xy,h.x); vec3 p1=vec3(a0.zw,h.y); vec3 p2=vec3(a1.xy,h.z); vec3 p3=vec3(a1.zw,h.w);
  vec4 norm=taylorInvSqrt(vec4(dot(p0,p0),dot(p1,p1),dot(p2,p2),dot(p3,p3)));
  p0*=norm.x; p1*=norm.y; p2*=norm.z; p3*=norm.w;
  vec4 m=max(0.6-vec4(dot(x0,x0),dot(x1,x1),dot(x2,x2),dot(x3,x3)),0.0); m=m*m;
  return 42.0*dot(m*m,vec4(dot(p0,x0),dot(p1,x1),dot(p2,x2),dot(p3,x3)));
}`;

const CORE_VERTEX = /* glsl */ `
uniform float uTime; uniform float uAmp;
varying vec3 vNormal; varying vec3 vView; varying float vNoise;
${NOISE}
float field(vec3 p){
  return snoise(p*1.4+vec3(uTime*0.55,uTime*0.4,-uTime*0.45))
       + 0.18*snoise(p*3.0-vec3(uTime*0.9));
}
vec3 displaced(vec3 p){ return p + normalize(p)*field(p)*uAmp; }
void main(){
  vec3 n = normalize(position);
  vec3 t = normalize(cross(n, abs(n.y) < 0.99 ? vec3(0.0,1.0,0.0) : vec3(1.0,0.0,0.0)));
  vec3 b = cross(n, t);
  vec3 p0 = displaced(position);
  vec3 p1 = displaced(position + t*0.01);
  vec3 p2 = displaced(position + b*0.01);
  vNormal = normalize(normalMatrix * normalize(cross(p1-p0, p2-p0)));
  vNoise = field(position);
  vec4 mv = modelViewMatrix * vec4(p0, 1.0);
  vView = -mv.xyz;
  gl_Position = projectionMatrix * mv;
}`;

const CORE_FRAGMENT = /* glsl */ `
uniform vec3 uColorA; uniform vec3 uColorB; uniform vec3 uUser;
uniform float uGlow; uniform float uUserLevel;
varying vec3 vNormal; varying vec3 vView; varying float vNoise;
void main(){
  vec3 N = normalize(vNormal); vec3 V = normalize(vView);
  float facing = max(dot(N, V), 0.0);
  float fres = pow(1.0 - facing, 2.4);
  float t = clamp(vNoise*0.45+0.5, 0.0, 1.0);
  vec3 col = mix(uColorA, uColorB, t);
  vec3 c = col*(0.12 + 0.55*t*t) + col*fres*1.9 + vec3(1.0)*pow(fres, 6.0)*0.6;
  c += uUser * fres * uUserLevel * 1.6;   // the user's voice warms the rim
  gl_FragColor = vec4(c*uGlow, 1.0);
}`;

function Core({ look, agent, user }: { look: Live<Look>; agent: Live<number>; user: Live<number> }) {
  const mat = useRef<THREE.ShaderMaterial>(null);
  const mesh = useRef<THREE.Mesh>(null);
  const cur = useRef({ amp: 0.08, speed: 0.5, glow: 0.8, time: 0 });
  const colors = useRef({ a: LOOKS.off.a.clone(), b: LOOKS.off.b.clone() });
  const uniforms = useMemo(
    () => ({
      uTime: { value: 0 },
      uAmp: { value: 0.08 },
      uGlow: { value: 0.8 },
      uColorA: { value: new THREE.Color() },
      uColorB: { value: new THREE.Color() },
      uUser: { value: USER_COLOR.clone() },
      uUserLevel: { value: 0 },
    }),
    [],
  );

  useFrame((_, dt) => {
    const L = look.current;
    const a = agent.current;
    const u = user.current;
    const c = cur.current;
    const k = Math.min(1, dt * 4);
    c.amp += (L.amp + a * 0.4 + u * 0.05 - c.amp) * k;
    c.speed += (L.speed + a * 1.4 - c.speed) * k;
    c.glow += (L.glow + a * 0.55 - c.glow) * k;
    c.time += dt * c.speed;
    colors.current.a.lerp(L.a, k * 0.6);
    colors.current.b.lerp(L.b, k * 0.6);
    if (!mat.current || !mesh.current) return;
    const un = mat.current.uniforms;
    un.uTime.value = c.time;
    un.uAmp.value = c.amp;
    un.uGlow.value = c.glow;
    un.uColorA.value.copy(colors.current.a);
    un.uColorB.value.copy(colors.current.b);
    un.uUserLevel.value = u;
    const breathe = 1 + Math.sin(c.time * 1.3) * 0.015 + a * 0.06;
    mesh.current.scale.setScalar(breathe);
    mesh.current.rotation.y += dt * 0.15;
  });

  return (
    <mesh ref={mesh}>
      <icosahedronGeometry args={[1, 48]} />
      <shaderMaterial
        ref={mat}
        uniforms={uniforms}
        vertexShader={CORE_VERTEX}
        fragmentShader={CORE_FRAGMENT}
      />
    </mesh>
  );
}

function Shell({ look }: { look: Live<Look> }) {
  const mesh = useRef<THREE.Mesh>(null);
  const mat = useRef<THREE.MeshBasicMaterial>(null);
  useFrame((_, dt) => {
    if (!mesh.current || !mat.current) return;
    mesh.current.rotation.y -= dt * 0.08 * (1 + look.current.spin);
    mesh.current.rotation.x += dt * 0.03;
    mat.current.color.lerp(look.current.b, Math.min(1, dt * 2));
  });
  return (
    <mesh ref={mesh}>
      <icosahedronGeometry args={[1.38, 1]} />
      <meshBasicMaterial
        ref={mat}
        wireframe
        transparent
        opacity={0.13}
        blending={THREE.AdditiveBlending}
        depthWrite={false}
      />
    </mesh>
  );
}

const RINGS = [
  { r: 1.7, tube: 0.006, tilt: [1.2, 0.2, 0], speed: 0.6, sat: 0.03 },
  { r: 1.92, tube: 0.004, tilt: [0.4, 1.1, 0.3], speed: -0.45, sat: 0.025 },
  { r: 2.15, tube: 0.008, tilt: [1.6, -0.5, 0.6], speed: 0.3, sat: 0.035 },
] as const;

function Gyroscope({ look, agent }: { look: Live<Look>; agent: Live<number> }) {
  const groups = useRef<(THREE.Group | null)[]>([]);
  const mats = useRef<(THREE.MeshBasicMaterial | null)[]>([]);
  useFrame((_, dt) => {
    const spin = look.current.spin + agent.current * 0.8;
    groups.current.forEach((g, i) => {
      if (g) g.rotation.z += dt * RINGS[i].speed * spin;
    });
    mats.current.forEach((m) => m?.color.lerp(look.current.b, Math.min(1, dt * 2)));
  });
  return (
    <>
      {RINGS.map((ring, i) => (
        <group key={i} rotation={ring.tilt as unknown as THREE.Euler}>
          <group ref={(g) => { groups.current[i] = g; }}>
            <mesh>
              <torusGeometry args={[ring.r, ring.tube, 8, 160]} />
              <meshBasicMaterial
                ref={(m) => { mats.current[i] = m; }}
                transparent
                opacity={0.55}
                blending={THREE.AdditiveBlending}
                depthWrite={false}
              />
            </mesh>
            <mesh position={[ring.r, 0, 0]}>
              <sphereGeometry args={[ring.sat, 12, 12]} />
              <meshBasicMaterial color="#ffffff" />
            </mesh>
          </group>
        </group>
      ))}
    </>
  );
}

function Particles({ look, agent }: { look: Live<Look>; agent: Live<number> }) {
  const points = useRef<THREE.Points>(null);
  const mat = useRef<THREE.PointsMaterial>(null);
  const positions = useMemo(() => {
    const n = 900;
    const arr = new Float32Array(n * 3);
    for (let i = 0; i < n; i++) {
      const r = 2.3 + Math.random() * 1.4;
      const th = Math.random() * Math.PI * 2;
      const ph = Math.acos(2 * Math.random() - 1);
      arr.set([r * Math.sin(ph) * Math.cos(th), r * Math.cos(ph), r * Math.sin(ph) * Math.sin(th)], i * 3);
    }
    return arr;
  }, []);
  useFrame((_, dt) => {
    if (!points.current || !mat.current) return;
    points.current.rotation.y += dt * 0.05 * (1 + look.current.spin);
    points.current.rotation.x += dt * 0.01;
    const target = 1 + agent.current * 0.12;
    const s = points.current.scale.x;
    points.current.scale.setScalar(s + (target - s) * Math.min(1, dt * 6));
    mat.current.color.lerp(look.current.b, Math.min(1, dt * 2));
  });
  return (
    <points ref={points}>
      <bufferGeometry>
        <bufferAttribute attach="attributes-position" args={[positions, 3]} />
      </bufferGeometry>
      <pointsMaterial
        ref={mat}
        size={0.018}
        sizeAttenuation
        transparent
        opacity={0.7}
        blending={THREE.AdditiveBlending}
        depthWrite={false}
      />
    </points>
  );
}

/** The user's voice: a warm halo and ripples that expand while they speak. */
function VoiceHalo({ user }: { user: Live<number> }) {
  const halo = useRef<THREE.Mesh>(null);
  const haloMat = useRef<THREE.MeshBasicMaterial>(null);
  const ripples = useRef<(THREE.Mesh | null)[]>([]);
  const phases = useRef([0, 0.33, 0.66]);
  useFrame((_, dt) => {
    const u = user.current;
    if (halo.current && haloMat.current) {
      halo.current.scale.setScalar(1 + u * 0.22);
      haloMat.current.opacity = Math.min(0.75, u * 1.2);
    }
    phases.current = phases.current.map((p) => (p + dt * (0.35 + u * 1.2)) % 1);
    ripples.current.forEach((m, i) => {
      if (!m) return;
      const p = phases.current[i];
      m.scale.setScalar(1 + p * 0.9);
      (m.material as THREE.MeshBasicMaterial).opacity = (1 - p) * Math.min(0.5, u);
    });
  });
  return (
    <group>
      <mesh ref={halo}>
        <ringGeometry args={[1.47, 1.5, 160]} />
        <meshBasicMaterial
          ref={haloMat}
          color={USER_COLOR}
          transparent
          opacity={0}
          blending={THREE.AdditiveBlending}
          depthWrite={false}
        />
      </mesh>
      {[0, 1, 2].map((i) => (
        <mesh key={i} ref={(m) => { ripples.current[i] = m; }}>
          <ringGeometry args={[1.5, 1.515, 160]} />
          <meshBasicMaterial
            color={USER_COLOR}
            transparent
            opacity={0}
            blending={THREE.AdditiveBlending}
            depthWrite={false}
          />
        </mesh>
      ))}
    </group>
  );
}

function Scene({ state, agent, user }: { state: OrbState; agent: Live<number>; user: Live<number> }) {
  const current = useRef<Look>(LOOKS[state]);
  current.current = LOOKS[state];
  const root = useRef<THREE.Group>(null);
  useFrame(({ clock, pointer }, dt) => {
    if (!root.current) return;
    // A slow float, and a slight tilt towards the pointer for depth.
    root.current.position.y = Math.sin(clock.elapsedTime * 0.8) * 0.05;
    const k = Math.min(1, dt * 2);
    root.current.rotation.x += (-pointer.y * 0.25 - root.current.rotation.x) * k;
    root.current.rotation.y += (pointer.x * 0.35 - root.current.rotation.y) * k;
  });
  return (
    <group ref={root}>
      <Core look={current} agent={agent} user={user} />
      <Shell look={current} />
      <Gyroscope look={current} agent={agent} />
      <Particles look={current} agent={agent} />
      <VoiceHalo user={user} />
    </group>
  );
}

export function JarvisOrb({
  state,
  agentLevel = ZERO,
  userLevel = ZERO,
  className,
}: {
  state: OrbState;
  agentLevel?: Live<number>;
  userLevel?: Live<number>;
  className?: string;
}) {
  return (
    <div className={className}>
      <Canvas
        camera={{ position: [0, 0, 6.9], fov: 42 }}
        dpr={[1, 2]}
        gl={{ antialias: true, alpha: true, powerPreference: 'high-performance' }}
      >
        <Scene state={state} agent={agentLevel} user={userLevel} />
        <EffectComposer>
          <Bloom mipmapBlur intensity={1.25} luminanceThreshold={0.12} luminanceSmoothing={0.35} radius={0.72} />
        </EffectComposer>
      </Canvas>
    </div>
  );
}
