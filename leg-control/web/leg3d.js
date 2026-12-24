// Draws the leg. Built z-up in the leg's own frame (x forward, y outward), then tipped into three's y-up.
import * as T from './vendor/three.js';

const RAD = Math.PI / 180;
const rot = ([x, y], deg) => {
  const c = Math.cos(deg * RAD), s = Math.sin(deg * RAD);
  return [c * x - s * y, s * x + c * y];
};
const sub = (a, b) => [a[0] - b[0], a[1] - b[1]];

export class Leg3D {
  constructor(canvas, geo, onDrag) {
    this.geo = geo;
    this.canvas = canvas;
    this.pose = null;
    this.trail = [];
    this.renderer = new T.WebGLRenderer({ canvas, antialias: true });
    this.renderer.setPixelRatio(Math.min(devicePixelRatio, 2));
    this.renderer.shadowMap.enabled = true;
    this.renderer.shadowMap.type = T.PCFShadowMap;
    this.scene = new T.Scene();
    this.scene.background = new T.Color('#e6ebef');
    this.camera = new T.PerspectiveCamera(32, 1, 10, 4000);
    this.camera.position.set(250, 40, -640);
    this.controls = new T.OrbitControls(this.camera, canvas);
    this.controls.target.set(5, -72, 0);
    this.controls.minDistance = 200;
    this.controls.maxDistance = 1400;
    this.controls.addEventListener('change', () => { this.dirty = true; });

    this.scene.add(new T.HemisphereLight('#ffffff', '#b9c4cc', 2.1));
    const sun = new T.DirectionalLight('#ffffff', 2.4);
    sun.position.set(180, 420, -300);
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
      if (this.dirty) { this.dirty = false; this.renderer.render(this.scene, this.camera); }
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
    const print = this.mat('#3f7fc4'), print2 = this.mat('#5aa287'), steel = this.mat('#aab4bd', 0.7, 0.35);
    const dark = this.mat('#39434d'), rubber = this.mat('#20262c', 0, 0.9), standM = this.mat('#c5ced6');
    this.servoMat = {};
    for (const n of ['abd', 'hip', 'knee']) this.servoMat[n] = this.mat('#39434d');

    const root = this.root = new T.Group();
    root.rotation.x = -Math.PI / 2;
    this.scene.add(root);

    const floor = -(130 + g.foot_ball_r);
    const shadow = new T.Mesh(new T.PlaneGeometry(1600, 1600), new T.ShadowMaterial({ opacity: 0.18 }));
    shadow.position.z = floor;
    shadow.receiveShadow = true;
    root.add(shadow);
    const grid = new T.GridHelper(800, 32, '#aebac4', '#cdd6dd');
    grid.position.y = floor;
    this.scene.add(grid);

    // Test stand (a stand-in: only the leg itself is from CAD)
    this.add(root, new T.BoxGeometry(150, 90, 8), standM, -40, -95, floor + 4);
    this.add(root, new T.BoxGeometry(22, 22, 170), standM, -72, -80, floor + 85);
    this.add(root, new T.BoxGeometry(40, 20, 38), this.servoMat.abd, -72, -50, 12).rotation.y = 0;
    this.add(root, new T.BoxGeometry(22, 34, 10), standM, -72, -72, 22);

    const abd = this.abdG = new T.Group();
    root.add(abd);
    // bracket from the abduction shaft (along x) to the hip servo
    const shaft = this.pin(abd, 6, 30, steel, -42, 0, 0);
    shaft.rotation.z = Math.PI / 2;
    this.add(root, new T.BoxGeometry(14, 52, 14), standM, -60, -24, 0);
    this.add(abd, new T.BoxGeometry(6, 44, 34), dark, -28, -18, 0);
    this.add(abd, new T.BoxGeometry(44, 38, 21), this.servoMat.hip, -4, -34 + g.abd_offset, 0);

    const hip = this.hipG = new T.Group();
    hip.position.y = g.abd_offset;
    abd.add(hip);
    this.pin(hip, 10, 30, steel, 0, -4, 0);
    this.bar(hip, [0, 0], [0, -g.thigh], 11, 9, 4, print);

    const hipCad = [g.knee_joint[0] - g.thigh * Math.sin(g.cad_thigh_angle * RAD),
                    g.knee_joint[1] + g.thigh * Math.cos(g.cad_thigh_angle * RAD)];
    const toThigh = p => rot(sub(p, hipCad), -g.cad_thigh_angle);
    this.S = toThigh(g.knee_servo_shaft);
    this.hornVec = rot(sub(g.horn_tip, g.knee_servo_shaft), -g.cad_thigh_angle);
    this.crankVec = rot(sub(g.crank_tip, g.knee_joint), -g.cad_knee_angle - g.cad_thigh_angle);
    this.hornLen = Math.hypot(...this.hornVec);
    this.rodLen = Math.hypot(...sub(g.horn_tip, g.crank_tip));

    const link = this.mat('#e9b13c', 0.2, 0.45);
    this.linkY = 15;
    this.add(hip, new T.BoxGeometry(21, 34, 40), this.servoMat.knee, this.S[0], -9, this.S[1] + 9);
    this.pin(hip, 5, 12, steel, this.S[0], 12, this.S[1]);
    this.horn = this.bar(hip, this.S, [this.S[0] + this.hornLen, this.S[1]], 5, 3, this.linkY, steel);
    this.rod = this.bar(hip, [0, 0], [this.rodLen, 0], 3, 3, this.linkY + 5, link);

    const knee = this.kneeG = new T.Group();
    knee.position.z = -g.thigh;
    hip.add(knee);
    this.pin(knee, 8, 26, steel, 0, 6, 0);
    this.bar(knee, [0, 0], [0, -g.shank], 8, 8, 13, print2);
    this.bar(knee, [0, 0], this.crankVec, 6, 5, 13, print2);
    this.foot = this.add(knee, new T.SphereGeometry(g.foot_ball_r * F, 36, 24), rubber, 0, 0, -g.shank);
    this.footMat = rubber;

    this.trailGeo = new T.BufferGeometry();
    this.trailGeo.setAttribute('position', new T.BufferAttribute(new Float32Array(150 * 3), 3));
    this.trailGeo.setDrawRange(0, 0);
    const line = new T.Line(this.trailGeo, new T.LineBasicMaterial({ color: '#c9430a' }));
    line.frustumCulled = false;
    root.add(line);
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

  setPose([abd, hip, knee]) {
    const key = abd + '|' + hip + '|' + knee;
    if (key === this.pose) return;
    this.pose = key;
    this.abdG.rotation.x = abd * RAD;
    this.hipG.rotation.y = -hip * RAD;
    this.kneeG.rotation.y = -knee * RAD;
    const h = rot(this.hornVec, this.hornAngle(knee)), c = rot(this.crankVec, knee);
    const tip = [this.S[0] + h[0], this.S[1] + h[1]];
    this.place(this.horn, this.S, tip, this.linkY);
    this.place(this.rod, tip, [c[0], c[1] - this.geo.thigh], this.linkY + 5);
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
    this.trail.forEach((p, i) => attr.setXYZ(i, ...p));
    attr.needsUpdate = true;
    this.trailGeo.setDrawRange(0, this.trail.length);
    this.dirty = true;
  }

  setPower(flags) {
    for (const [n, on] of Object.entries(flags)) this.servoMat[n].color.set(on ? '#d9500f' : '#39434d');
    this.dirty = true;
  }

  enableDrag(onDrag) {
    const ray = new T.Raycaster(), plane = new T.Plane(), hit = new T.Vector3(), grab = new T.Vector3();
    let dragging = false;
    const aim = e => {
      const r = this.canvas.getBoundingClientRect();
      ray.setFromCamera(new T.Vector2((e.clientX - r.left) / r.width * 2 - 1, 1 - (e.clientY - r.top) / r.height * 2), this.camera);
    };
    const over = e => { aim(e); return ray.intersectObject(this.foot).length > 0; };
    // Capture phase, so a grab on the foot is claimed before OrbitControls sees it.
    this.canvas.addEventListener('pointerdown', e => {
      if (e.button || !over(e)) return;
      e.stopImmediatePropagation();
      const centre = this.foot.getWorldPosition(new T.Vector3());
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
    this.renderer.setSize(w, h, false);
    this.camera.aspect = w / h;
    this.camera.updateProjectionMatrix();
    this.dirty = true;
  }
}
