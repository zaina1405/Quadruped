// Draws the leg. Built z-up in the leg's own frame (x forward, y outward), then tipped into three's y-up.
import * as T from './vendor/three.js';

const RAD = Math.PI / 180;
const rot = ([x, y], deg) => {
  const c = Math.cos(deg * RAD), s = Math.sin(deg * RAD);
  return [c * x - s * y, s * x + c * y];
};
const sub = (a, b) => [a[0] - b[0], a[1] - b[1]];

export class Leg3D {
  // `inset` returns how much of the right and bottom edges the panels cover, in px.
  constructor(canvas, geo, { onDrag, onFrame, inset }) {
    this.inset = inset;
    this.onFrame = onFrame;
    this.geo = geo;
    this.canvas = canvas;
    this.pose = null;
    this.trail = [];
    this.renderer = new T.WebGLRenderer({ canvas, antialias: true, alpha: true });
    this.renderer.setPixelRatio(Math.min(devicePixelRatio, 2));
    this.renderer.shadowMap.enabled = true;
    this.renderer.shadowMap.type = T.PCFShadowMap;
    this.scene = new T.Scene();
    this.renderer.toneMapping = T.ACESFilmicToneMapping;
    const pmrem = new T.PMREMGenerator(this.renderer);
    this.scene.environment = pmrem.fromScene(new T.RoomEnvironment(), 0.03).texture;   // something for the metal to reflect
    this.scene.environmentIntensity = 0.95;
    this.camera = new T.PerspectiveCamera(30, 1, 10, 4000);
    this.camera.position.set(225, 55, -600);
    this.controls = new T.OrbitControls(this.camera, canvas);
    this.controls.target.set(-14, -62, -30);
    this.controls.enableDamping = true;
    this.controls.maxPolarAngle = 1.62;
    this.controls.minDistance = 200;
    this.controls.maxDistance = 1400;
    this.controls.addEventListener('change', () => { this.dirty = true; });

    const sun = new T.DirectionalLight('#ffffff', 2.6);
    sun.position.set(180, 420, -300);
    const rim = new T.DirectionalLight('#9dc3ff', 1.7);                // cool edge light from behind
    rim.position.set(-300, 160, 380);
    this.scene.add(rim);
    sun.castShadow = true;
    sun.shadow.mapSize.set(1024, 1024);
    Object.assign(sun.shadow.camera, { left: -260, right: 260, top: 260, bottom: -260, near: 50, far: 1000 });
    this.scene.add(sun);

    this.build();
    this.enableDrag(onDrag);
    new ResizeObserver(() => this.resize()).observe(canvas.parentElement);
    this.resize();
    const loop = () => {
      this.controls.update();
      if (this.dirty) {
        this.dirty = false;
        this.renderer.render(this.scene, this.camera);
        this.onFrame?.();
      }
      requestAnimationFrame(loop);
    };
    loop();
  }

  mat(color, metalness = 0.05, roughness = 0.6) {
    return new T.MeshStandardMaterial({ color, metalness, roughness });
  }

  add(parent, geometry, material, x = 0, y = 0, z = 0) {
    const m = new T.Mesh(geometry, material);
    m.position.set(x, y, z);
    m.castShadow = m.receiveShadow = true;
    parent.add(m);
    return m;
  }

  // Rounded flat bar between two pivots, lying in the x/z plane, `thick` mm deep in y.
  bar(parent, a, b, r, thick, y, material) {
    const len = Math.hypot(b[0] - a[0], b[1] - a[1]);
    const s = new T.Shape();
    s.absarc(0, 0, r, Math.PI / 2, Math.PI * 1.5);
    s.absarc(len, 0, r, -Math.PI / 2, Math.PI / 2);
    const g = new T.ExtrudeGeometry(s, { depth: thick, bevelEnabled: true, bevelSize: 0.8, bevelThickness: 0.8, bevelSegments: 2, curveSegments: 20 });
    g.translate(0, 0, -thick / 2);
    g.rotateX(Math.PI / 2);                              // shape's x/y becomes x/z
    const m = this.add(parent, g, material);
    this.place(m, a, b, y);
    return m;
  }

  place(m, a, b, y) {
    m.position.set(a[0], y, a[1]);
    m.rotation.y = -Math.atan2(b[1] - a[1], b[0] - a[0]);
  }

  pin(parent, r, len, material, x, y, z) {
    return this.add(parent, new T.CylinderGeometry(r, r, len, 28), material, x, y, z);   // axis is already y
  }

  build() {
    const g = this.geo, F = 1;
    const print = this.mat('#c3c7ce', 1, 0.3), print2 = this.mat('#8d939d', 1, 0.28), steel = this.mat('#e4e7ec', 1, 0.16);
    const dark = this.mat('#4a4e57', 0.9, 0.42), rubber = this.mat('#17181b', 0, 0.75), standM = this.mat('#2b2d33', 0.7, 0.5);
    this.servoMat = {};
    this.parts = {};
    for (const n of ['abd', 'hip', 'knee']) this.servoMat[n] = this.mat('#33363d', 0.5, 0.38);

    const root = this.root = new T.Group();
    root.rotation.x = -Math.PI / 2;
    this.scene.add(root);

    const floor = -(130 + g.foot_ball_r);
    this.buildFloor(root, floor);

    const abd = this.abdG = new T.Group(), hip = this.hipG = new T.Group(), knee = this.kneeG = new T.Group();
    const horn = this.hornG = new T.Group();               // +x runs along the horn
    root.add(abd);
    hip.position.y = g.abd_offset;
    abd.add(hip);
    knee.position.z = -g.thigh;
    hip.add(knee, horn);

    // Simple shapes for each part. loadParts() swaps in the real ones from leg.glb.
    const part = (name, parent, material) => {
      const group = new T.Group();
      parent.add(group);
      this.parts[name] = { group, material };
      return group;
    };
    const base = part('base', root, standM);
    this.add(base, new T.BoxGeometry(80, 60, 7), standM, 74, -22, floor + 3.5);
    this.add(base, new T.BoxGeometry(20, 24, -floor - 10), standM, 74, -12, (floor - 10) / 2);
    this.add(part('servo_abd', root, this.servoMat.abd), new T.BoxGeometry(40, 21, 38), this.servoMat.abd, 62, 0, 0);

    const bracket = part('abd', abd, dark);
    this.pin(bracket, 6, 26, steel, 36, 0, 0).rotation.z = Math.PI / 2;
    this.add(bracket, new T.BoxGeometry(6, 58, 34), dark, 26, 12, 0);
    this.add(part('servo_hip', abd, this.servoMat.hip), new T.BoxGeometry(40, 38, 21), this.servoMat.hip, 3, g.abd_offset - 29, 0);

    const thigh = part('thigh', hip, print);
    this.pin(thigh, 10, 30, steel, 0, -4, 0);
    this.bar(thigh, [0, 0], [0, -g.thigh], 11, 9, 4, print);

    const hipCad = [g.knee_joint[0] - g.thigh * Math.sin(g.cad_thigh_angle * RAD),
                    g.knee_joint[1] + g.thigh * Math.cos(g.cad_thigh_angle * RAD)];
    const toThigh = p => rot(sub(p, hipCad), -g.cad_thigh_angle);
    this.S = toThigh(g.knee_servo_shaft);
    this.hornVec = rot(sub(g.horn_tip, g.knee_servo_shaft), -g.cad_thigh_angle);
    this.crankVec = rot(sub(g.crank_tip, g.knee_joint), -g.cad_knee_angle - g.cad_thigh_angle);
    this.hornLen = Math.hypot(...this.hornVec);
    this.rodLen = Math.sqrt(g.pushrod_length ** 2 - g.pushrod_sideways ** 2);
    horn.position.set(this.S[0], 0, this.S[1]);

    this.add(part('servo_knee', hip, this.servoMat.knee), new T.BoxGeometry(21, 34, 40), this.servoMat.knee, this.S[0], -9, this.S[1] + 9);
    const arm = part('horn', horn, steel);
    this.pin(arm, 5, 12, steel, 0, 12, 0);
    this.bar(arm, [0, 0], [this.hornLen, 0], 5, 3, 15, steel);
    const shank = part('shank', knee, print2);
    this.pin(shank, 8, 26, steel, 0, 6, 0);
    this.bar(shank, [0, 0], [0, -g.shank], 8, 8, 13, print2);
    this.bar(shank, [0, 0], this.crankVec, 6, 5, 13, print2);
    this.foot = part('foot', knee, rubber);
    this.add(this.foot, new T.SphereGeometry(g.foot_ball_r, 36, 24), rubber, 0, 0, -g.shank);

    // Pushrod: a unit-long rod stretched between two balls. It isn't in the CAD, so it is always drawn.
    const rodMat = this.mat('#ffffff', 1, 0.1);
    this.rod = this.add(hip, new T.CylinderGeometry(2.2, 2.2, 1, 20), rodMat);
    this.balls = [0, 1].map(() => this.add(hip, new T.SphereGeometry(4.6, 24, 16), rodMat));
    this.rodY = [20, 20];                                   // horn end, shank end: distance out from the leg plane

    this.arcs = { hip: this.arc(abd, g.abd_offset, 0), knee: this.arc(hip, 0, -g.thigh) };
    this.anchors = { abd: [root, 62, 0, 16], hip: [hip, 0, 20, 0], knee: [knee, 0, 20, 0], foot: [knee, 0, 12, -g.shank] };

    this.trailGeo = new T.BufferGeometry();
    for (const name of ['position', 'color']) this.trailGeo.setAttribute(name, new T.BufferAttribute(new Float32Array(150 * 3), 3));
    this.trailGeo.setDrawRange(0, 0);
    const line = new T.Line(this.trailGeo, new T.LineBasicMaterial({ vertexColors: true, transparent: true, blending: T.AdditiveBlending, depthTest: false, toneMapped: false }));
    line.frustumCulled = false;
    root.add(line);
  }

  // Swap the simple shapes for the real parts. Each node of leg.glb is named after a part and
  // already sits in that part's own joint frame (tools/make_leg_glb.py does that).
  async loadParts(url) {
    const { scene } = await new T.GLTFLoader().loadAsync(url);
    for (const node of [...scene.children]) {
      const part = this.parts[node.name];
      if (!part) continue;
      part.group.clear();
      node.traverse(m => { if (m.isMesh) { m.material = part.material; m.castShadow = m.receiveShadow = true; } });
      part.group.add(node);
      if (node.userData.rod_y !== undefined) this.rodY[node.name === 'horn' ? 0 : 1] = node.userData.rod_y;
    }
    this.pose = null;                                       // redraw the pushrod at its real width
  }

  // A round plinth with degree ticks, fading into the dark.
  buildFloor(root, z) {
    const glass = this.mat('#0b0d11', 0, 0.62);
    glass.envMap = this.scene.environment;               // its own copy, so it can be dimmer than the metal
    glass.envMapIntensity = 0.12;
    const disc = this.add(root, new T.CylinderGeometry(185, 188, 5, 120), glass, -25, 25, z - 2.5);
    disc.rotation.x = Math.PI / 2;
    disc.castShadow = false;
    const ticks = [];
    for (let i = 0; i < 120; i++) {
      const a = i * Math.PI / 60, r = i % 10 ? 174 : 166;
      ticks.push(r * Math.cos(a) - 25, r * Math.sin(a) + 25, z + 0.4, 180 * Math.cos(a) - 25, 180 * Math.sin(a) + 25, z + 0.4);
    }
    const g = new T.BufferGeometry();
    g.setAttribute('position', new T.BufferAttribute(new Float32Array(ticks), 3));
    root.add(new T.LineSegments(g, new T.LineBasicMaterial({ color: '#6d727c' })));
  }

  // Translucent sweep showing how far a joint may turn.
  arc(parent, y, z) {
    const m = new T.Mesh(new T.BufferGeometry(), new T.MeshBasicMaterial({ color: '#8fbaff', transparent: true, opacity: 0.38, side: T.DoubleSide, depthWrite: false, toneMapped: false }));
    m.position.set(0, y + 24, z);
    parent.add(m);
    return m;
  }

  setLimits(limits) {
    for (const [n, m] of Object.entries(this.arcs)) {
      const [lo, hi] = limits[n];
      m.geometry.dispose();
      m.geometry = new T.RingGeometry(30, 33, 64, 1, (lo - 90) * RAD, (hi - lo) * RAD);
      m.geometry.rotateX(Math.PI / 2);
    }
    this.dirty = true;
  }

  // Where a joint is on the canvas, in CSS pixels.
  screen(name) {
    const [parent, x, y, z] = this.anchors[name];
    const p = parent.localToWorld(new T.Vector3(x, y, z)).project(this.camera);
    return [(p.x + 1) / 2 * this.width, (1 - p.y) / 2 * this.height];
  }

  // Same four-bar solution as legctl/kinematics.py, needed here to preview typed-in angles.
  hornAngle(knee) {
    const g = this.geo, S = g.knee_servo_shaft;
    const crank = rot(sub(g.crank_tip, g.knee_joint), knee - g.cad_knee_angle);
    const v = [g.knee_joint[0] + crank[0] - S[0], g.knee_joint[1] + crank[1] - S[1]];
    const d = Math.hypot(...v), a = (this.hornLen ** 2 - this.rodLen ** 2 + d * d) / (2 * d);
    const h0 = sub(g.horn_tip, S), c0 = sub(g.crank_tip, S);
    const side = Math.sign(c0[0] * h0[1] - c0[1] * h0[0]);
    const h = side * Math.sqrt(Math.max(this.hornLen ** 2 - a * a, 0));
    const tip = [(a * v[0] - h * v[1]) / d, (a * v[1] + h * v[0]) / d];
    return (Math.atan2(tip[1], tip[0]) - Math.atan2(h0[1], h0[0])) / RAD;
  }

  setRod(length) {
    this.rodLen = length;
    this.pose = null;
  }

  setPose([abd, hip, knee]) {
    const key = abd + '|' + hip + '|' + knee;
    if (key === this.pose) return;
    this.pose = key;
    this.abdG.rotation.x = abd * RAD;
    this.hipG.rotation.y = -hip * RAD;
    this.kneeG.rotation.y = -knee * RAD;
    const h = rot(this.hornVec, this.hornAngle(knee)), c = rot(this.crankVec, knee);
    this.hornG.rotation.y = -Math.atan2(h[1], h[0]);
    const a = new T.Vector3(this.S[0] + h[0], this.rodY[0], this.S[1] + h[1]);
    const b = new T.Vector3(c[0], this.rodY[1], c[1] - this.geo.thigh);
    this.balls[0].position.copy(a);
    this.balls[1].position.copy(b);
    this.rod.position.copy(a).add(b).multiplyScalar(0.5);
    this.rod.scale.y = a.distanceTo(b);
    this.rod.quaternion.setFromUnitVectors(new T.Vector3(0, 1, 0), b.sub(a).normalize());
    this.dirty = true;
  }

  addTrail(p) {
    const last = this.trail[this.trail.length - 1];
    if (last && Math.hypot(p[0] - last[0], p[1] - last[1], p[2] - last[2]) < 0.4) {
      if (++this.still > 40 && this.trail.length > 1) { this.trail = [p]; this.drawTrail(); }
      return;
    }
    this.still = 0;
    this.trail.push(p);
    if (this.trail.length > 150) this.trail.shift();
    this.drawTrail();
  }

  drawTrail() {
    const attr = this.trailGeo.attributes.position;
    const color = this.trailGeo.attributes.color;
    this.trail.forEach((p, i) => {
      attr.setXYZ(i, ...p);
      const f = (i / this.trail.length) ** 1.6;              // fades out toward the tail
      color.setXYZ(i, 0.45 * f, 0.72 * f, f);
    });
    attr.needsUpdate = color.needsUpdate = true;
    this.trailGeo.setDrawRange(0, this.trail.length);
    this.dirty = true;
  }

  setPower(flags) {
    for (const [n, on] of Object.entries(flags)) {
      this.servoMat[n].color.set(on ? '#ff6a1f' : '#33363d');
      this.servoMat[n].emissive.set(on ? '#ff4d00' : '#000000');
      this.servoMat[n].emissiveIntensity = 0.22;
    }
    this.dirty = true;
  }

  enableDrag(onDrag) {
    const ray = new T.Raycaster(), plane = new T.Plane(), hit = new T.Vector3(), grab = new T.Vector3();
    let dragging = false;
    const aim = e => {
      const r = this.canvas.getBoundingClientRect();
      ray.setFromCamera(new T.Vector2((e.clientX - r.left) / r.width * 2 - 1, 1 - (e.clientY - r.top) / r.height * 2), this.camera);
    };
    const over = e => { aim(e); return ray.intersectObject(this.foot, true).length > 0; };
    // Capture phase, so a grab on the foot is claimed before OrbitControls sees it.
    this.canvas.addEventListener('pointerdown', e => {
      if (e.button || !over(e)) return;
      e.stopImmediatePropagation();
      const centre = this.kneeG.localToWorld(new T.Vector3(0, 0, -this.geo.shank));
      const normal = new T.Vector3(0, 1, 0).transformDirection(this.hipG.matrixWorld);   // leg plane
      if (Math.abs(normal.dot(ray.ray.direction)) < 0.25) this.camera.getWorldDirection(normal);   // edge-on view
      plane.setFromNormalAndCoplanarPoint(normal, centre);
      if (!ray.ray.intersectPlane(plane, hit)) return;
      grab.copy(centre).sub(hit);
      dragging = true;
      this.canvas.setPointerCapture(e.pointerId);
    }, true);
    this.canvas.addEventListener('pointermove', e => {
      if (!dragging) { this.canvas.style.cursor = over(e) ? 'grab' : ''; return; }
      e.stopImmediatePropagation();
      this.canvas.style.cursor = 'grabbing';
      aim(e);
      if (ray.ray.intersectPlane(plane, hit)) {
        const p = this.root.worldToLocal(hit.add(grab));
        onDrag(p.x, p.y, p.z);
      }
    }, true);
    for (const type of ['pointerup', 'pointercancel']) {
      this.canvas.addEventListener(type, () => { dragging = false; }, true);
    }
  }

  resize() {
    const { clientWidth: w, clientHeight: h } = this.canvas.parentElement;
    if (!w || !h) return;
    Object.assign(this, { width: w, height: h });
    this.renderer.setSize(w, h, false);
    const { right, bottom } = this.inset();
    const freeW = w - right, freeH = h - bottom;
    this.camera.aspect = w / h;
    // Frame the leg in the part of the canvas the panels leave free.
    this.camera.zoom = Math.min(freeH / h, freeW / h * 1.05);
    this.camera.setViewOffset(w, h, right / 2, bottom / 2, w, h);
    this.dirty = true;
  }
}
