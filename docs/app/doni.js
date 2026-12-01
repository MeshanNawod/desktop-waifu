// Doni in 3D for phones: three.js + three-vrm. Tap = soft touch, long-press = hard touch, swipe = turn her.
import * as THREE from "three";
import { GLTFLoader } from "three/addons/loaders/GLTFLoader.js";
import { OrbitControls } from "three/addons/controls/OrbitControls.js";
import { VRMLoaderPlugin, VRMUtils } from "@pixiv/three-vrm";

const LOCAL = ["localhost", "127.0.0.1"].includes(location.hostname);
const RAW = LOCAL ? "../_local/" : "https://raw.githubusercontent.com/MeshanNawod/desktop-waifu/main/assets/";

export const FEELINGS = {
  joy:      { label: "Joy",      expr: { happy: 1 },                  pose: { armL: -1.05, armR: 1.05, foreL: 0.2, head: -0.08, spine: -0.04, bounce: 1 } },
  surprise: { label: "Surprise", expr: { surprised: 1 },              pose: { armL: -0.55, armR: 0.55, foreL: 1.2, head: -0.12, spine: -0.08 } },
  anger:    { label: "Anger",    expr: { angry: 1 },                  pose: { armL: -1.25, armR: 1.25, foreL: 1.6, head: 0.1, spine: 0.06 } },
  sadness:  { label: "Sadness",  expr: { sad: 1 },                    pose: { armL: -1.35, armR: 1.35, foreL: 0.1, head: 0.35, spine: 0.14 } },
  fear:     { label: "Fear",     expr: { surprised: 0.55, sad: 0.6 }, pose: { armL: -0.9, armR: 0.9, foreL: 2.0, head: 0.18, spine: 0.1, shake: 1 } },
  disgust:  { label: "Disgust",  expr: { angry: 0.45, sad: 0.35 },    pose: { armL: -1.2, armR: 1.0, foreL: 0.6, head: 0.05, turn: 0.45, spine: -0.03 } },
  guilt:    { label: "Guilt",    expr: { sad: 0.75 },                 pose: { armL: -1.15, armR: 1.15, foreL: 1.1, head: 0.3, turn: -0.2, spine: 0.08 } },
  shame:    { label: "Shame",    expr: { sad: 0.45, relaxed: 0.3 },   pose: { armL: -1.0, armR: 1.0, foreL: 2.1, head: 0.42, turn: 0.25, spine: 0.12 } },
  pride:    { label: "Pride",    expr: { happy: 0.6, relaxed: 0.5 },  pose: { armL: -1.25, armR: 1.25, foreL: 1.9, head: -0.2, spine: -0.1 } },
};
const TOUCH = {
  head:  { soft: ["joy", "Ehehe~ more headpats please!"], hard: ["anger", "Ow! Why would you hit my head?!"] },
  face:  { soft: ["shame", "M-my cheeks… don't squish them…"], hard: ["sadness", "That hurt… what did I do wrong?"] },
  chest: { soft: ["disgust", "Hey! Hands where I can see them!"], hard: ["fear", "W-wait, you're scaring me…"] },
  hand:  { soft: ["pride", "Holding hands? I'll lead the way!"], hard: ["surprise", "Whoa! You pulled me!"] },
  arm:   { soft: ["joy", "Hehe, that tickles."], hard: ["guilt", "Sorry… was I in your way?"] },
  legs:  { soft: ["surprise", "Eek! My legs are ticklish!"], hard: ["anger", "Don't kick me!"] },
};
const PET_NAMES = { cat: "Mochi", puppy: "Kuri", bunny: "Pudding" };

export function createDoni(stage, { onSay = () => {}, onProgress = () => {}, onReady = () => {}, onFail = () => {} } = {}) {
  const reduce = matchMedia("(prefers-reduced-motion: reduce)").matches;
  let renderer;
  try {
    renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true, powerPreference: "high-performance" });
  } catch (e) { onFail(e); return null; }
  renderer.setPixelRatio(Math.min(devicePixelRatio, 2));
  renderer.outputColorSpace = THREE.SRGBColorSpace;
  renderer.shadowMap.enabled = true;
  renderer.shadowMap.type = THREE.PCFSoftShadowMap;
  renderer.domElement.setAttribute("aria-label", "Doni in 3D. Tap to touch her, long-press for a hard touch, swipe to turn her.");
  renderer.domElement.setAttribute("role", "img");
  stage.prepend(renderer.domElement);

  const scene = new THREE.Scene();
  const camera = new THREE.PerspectiveCamera(30, 1, 0.1, 50);
  const controls = new OrbitControls(camera, renderer.domElement);
  controls.target.set(0, 0.86, 0);
  controls.enableDamping = true; controls.enableZoom = false; controls.enablePan = false;
  controls.minPolarAngle = Math.PI * 0.34; controls.maxPolarAngle = Math.PI * 0.53;
  controls.rotateSpeed = 0.7;
  controls.touches = { ONE: THREE.TOUCH.ROTATE, TWO: THREE.TOUCH.ROTATE };

  scene.add(new THREE.HemisphereLight(0xfff0f7, 0xb79ad6, 1.6));
  const sun = new THREE.DirectionalLight(0xffffff, 2.2);
  sun.position.set(1.6, 3.4, 2.4); sun.castShadow = true;
  sun.shadow.mapSize.set(1024, 1024);
  Object.assign(sun.shadow.camera, { left: -2, right: 2, top: 2.4, bottom: -1 });
  sun.shadow.radius = 6; sun.shadow.bias = -0.0005;
  scene.add(sun);
  const rim = new THREE.DirectionalLight(0xffb6d9, 1.4); rim.position.set(-2, 2, -2.5); scene.add(rim);
  const platMat = new THREE.MeshStandardMaterial({ color: 0x5a3352, roughness: 0.85 });
  const plat = new THREE.Mesh(new THREE.CylinderGeometry(1.55, 1.62, 0.16, 64), platMat);
  plat.position.y = -0.08; plat.receiveShadow = true; scene.add(plat);
  const ring = new THREE.Mesh(new THREE.TorusGeometry(1.585, 0.05, 16, 96), new THREE.MeshStandardMaterial({ color: 0xff9cc7, roughness: 0.7 }));
  ring.rotation.x = Math.PI / 2; scene.add(ring);
  const setDark = (dark) => platMat.color.set(dark ? 0x5a3352 : 0xffc4de);

  function resize() {
    const w = stage.clientWidth, h = stage.clientHeight;
    renderer.setSize(w, h, false); camera.aspect = w / h;
    const dist = w / h < 0.7 ? 6.0 : w / h < 1 ? 5.4 : 4.8;     // tall phone screens: step back so she fits
    camera.position.set(0, 1.2, dist);
    camera.updateProjectionMatrix();
  }
  new ResizeObserver(resize).observe(stage); resize();

  // ---- loading ----
  const loader = new GLTFLoader();
  loader.register((p) => new VRMLoaderPlugin(p));
  function load(url, ok, prog, tries = 3) {
    loader.load(url, ok, prog, (e) => tries > 1 ? setTimeout(() => load(url, ok, prog, tries - 1), 1500) : onFail(e));
  }
  let vrm = null; const bones = {};
  const lookTarget = new THREE.Object3D(); lookTarget.position.set(0, 1.35, 3); scene.add(lookTarget);

  const recoloured = new Map();
  function recolour(tex, [r, g, b, s]) {
    if (!tex || !tex.image) return tex;
    const key = tex.uuid + [r, g, b, s].join();
    if (recoloured.has(key)) return recoloured.get(key);
    const img = tex.image, cv = document.createElement("canvas");
    cv.width = img.width; cv.height = img.height;
    const cx = cv.getContext("2d", { willReadFrequently: true });
    cx.drawImage(img, 0, 0);
    const d = cx.getImageData(0, 0, cv.width, cv.height), px = d.data;
    for (let i = 0; i < px.length; i += 4) {
      const R = px[i] / 255, G = px[i + 1] / 255, B = px[i + 2] / 255;
      const k = Math.min(1.1, 0.66 + 0.7 * (0.3 * R + 0.59 * G + 0.11 * B));
      px[i] = 255 * Math.min(1, R + (r * k - R) * s);
      px[i + 1] = 255 * Math.min(1, G + (g * k - G) * s);
      px[i + 2] = 255 * Math.min(1, B + (b * k - B) * s);
    }
    cx.putImageData(d, 0, 0);
    const t = new THREE.CanvasTexture(cv);
    Object.assign(t, { flipY: tex.flipY, colorSpace: tex.colorSpace, wrapS: tex.wrapS, wrapT: tex.wrapT, channel: tex.channel });
    recoloured.set(key, t);
    return t;
  }
  const HIDE = ["arm_mat", "arm_plastic", "green_emit", "robo_face", "glass", "backpack_metal", "backpack_nm",
                "backpack_plastic", "armgear_plastic"];          // Seed-san's robot backpack (hidden in the app too)
  const COLORIZE = { hair: [1.0, 0.6, 0.78, 0.92], huku_bake: [1.0, 0.82, 0.92, 0.6], wear_metal: [0.95, 0.6, 0.85, 0.6], eye: [0.72, 0.45, 1.0, 0.55] };

  load(RAW + "models/Seed-san.vrm", (gltf) => {
    vrm = gltf.userData.vrm;
    VRMUtils.removeUnnecessaryVertices(gltf.scene);
    if (VRMUtils.combineSkeletons) VRMUtils.combineSkeletons(gltf.scene);
    VRMUtils.rotateVRM0(vrm);
    vrm.scene.traverse((o) => {
      if (!o.isMesh) return;
      o.castShadow = true; o.frustumCulled = false;
        if (/robo_arm/i.test(o.name) || [].concat(o.material).some((m) => HIDE.includes((m.name || "").replace(/ \(Outline\)$/, "")))) { o.visible = false; return; }
      [].concat(o.material).forEach((m) => {
        const key = Object.keys(COLORIZE).find((k) => (m.name || "").toLowerCase().includes(k));
        if (key && !m.userData.doni) {
          m.userData.doni = true;
          if (m.map) m.map = recolour(m.map, COLORIZE[key]);
          if (m.shadeMultiplyTexture) m.shadeMultiplyTexture = recolour(m.shadeMultiplyTexture, COLORIZE[key]);
          if (m.color) m.color.set(0xffffff);
          m.needsUpdate = true;
        }
      });
    });
    const hb = vrm.humanoid.getNormalizedBoneNode("head");
    if (hb) hb.scale.setScalar(1.08);
    ["hips", "spine", "chest", "neck", "head", "leftUpperArm", "rightUpperArm", "leftLowerArm", "rightLowerArm",
     "leftHand", "rightHand"].forEach((n) => { bones[n] = vrm.humanoid.getNormalizedBoneNode(n); });
    if (vrm.lookAt) vrm.lookAt.target = lookTarget;
    scene.add(vrm.scene);
    onReady();
  }, (x) => onProgress(x.total ? x.loaded / x.total : Math.min(0.95, x.loaded / 11e6)));

  // ---- pets ----
  const pets = [];
  const clip = (g, names) => { for (const n of names) { const c = g.animations.find((a) => a.name === n || a.name.endsWith("|" + n)); if (c) return c; } return null; };
  [["cat", 0.34, -2.2, 0.95], ["puppy", 0.42, 2.0, 1.0], ["bunny", 0.3, 0.9, 1.05]].forEach(([sp, size, ang, rad]) => {
    load(RAW + "pets/" + sp + ".glb", (g) => {
      const root = g.scene;
      root.traverse((o) => { if (o.isMesh) { o.castShadow = true; o.frustumCulled = false; } });
      const box = new THREE.Box3().setFromObject(root, true), dims = box.getSize(new THREE.Vector3()), ctr = box.getCenter(new THREE.Vector3());
      const s = size / dims.y; root.scale.setScalar(s);
      root.position.set(-ctr.x * s, -box.min.y * s, -ctr.z * s);
      const holder = new THREE.Group(); holder.add(root);
      holder.position.set(Math.cos(ang) * rad, 0, Math.sin(ang) * rad + 0.1);
      scene.add(holder);
      const mixer = new THREE.AnimationMixer(root);
      const A = { idle: clip(g, ["Idle", "Idle_2"]), walk: clip(g, ["Walk"]), happy: clip(g, ["Yes", "Jump", "Gallop_Jump", "Dance"]),
                  dance: clip(g, ["Dance", "Yes", "Jump"]), hurt: clip(g, ["HitRecieve", "HitReact", "Idle_HitReact_Left", "No"]) };
      const pet = { sp, holder, root, mixer, A, action: null, target: null, wait: 2 + Math.random() * 3, busy: 0 };
      play(pet, "idle"); pets.push(pet);
    }, undefined, 2);
  });
  function play(p, k, once) {
    const c = p.A[k] || p.A.idle; if (!c) return;
    const a = p.mixer.clipAction(c);
    if (p.action === a && !once) return;
    a.reset(); a.setLoop(once ? THREE.LoopOnce : THREE.LoopRepeat, Infinity); a.clampWhenFinished = !!once;
    if (p.action) a.crossFadeFrom(p.action, 0.25, false);
    a.play(); p.action = a;
    if (once) p.busy = c.duration;
  }
  function petTick(p, dt) {
    p.mixer.update(dt);
    if (p.busy > 0) { p.busy -= dt; if (p.busy <= 0) play(p, "idle"); return; }
    if (reduce) return;
    if (p.target) {
      const d = p.target.clone().sub(p.holder.position); d.y = 0;
      const dist = d.length();
      if (dist < 0.05) { p.target = null; p.wait = 3 + Math.random() * 5; play(p, "idle"); return; }
      d.normalize();
      let diff = Math.atan2(d.x, d.z) - p.holder.rotation.y; diff = Math.atan2(Math.sin(diff), Math.cos(diff));
      p.holder.rotation.y += diff * Math.min(1, dt * 5);
      p.holder.position.addScaledVector(d, Math.min(dist, dt * 0.32));
    } else if ((p.wait -= dt) <= 0) {
      const a = Math.random() * Math.PI * 2, r = 0.7 + Math.random() * 0.6;
      p.target = new THREE.Vector3(Math.cos(a) * r, 0, Math.sin(a) * r * 0.8 + 0.15);
      play(p, "walk");
    }
  }

  // ---- feelings ----
  let feeling = null, feelT = 0;
  const REST = { armL: -1.22, armR: 1.22, foreL: 0.25, head: 0, spine: 0, turn: 0 };
  const cur = { ...REST };
  function feel(k, text, tag, seconds = 4.2) {
    if (!FEELINGS[k]) return;
    feeling = k; feelT = seconds;
    if (text) onSay(text, tag || FEELINGS[k].label, k);
    if (k === "joy" || k === "pride") pets.forEach((p) => play(p, "happy", true));
    if (k === "fear" || k === "anger") pets.forEach((p) => { p.target = null; play(p, "hurt", true); });
  }

  // ---- touch: tap = soft, long-press = hard, swipe = turn ----
  const ray = new THREE.Raycaster(), ndc = new THREE.Vector2(), tmp = new THREE.Vector3();
  let down = null;
  renderer.domElement.addEventListener("pointerdown", (e) => { down = { x: e.clientX, y: e.clientY, t: performance.now() }; });
  renderer.domElement.addEventListener("pointerup", (e) => {
    if (!down || Math.hypot(e.clientX - down.x, e.clientY - down.y) > 10) { down = null; return; }
    const hard = performance.now() - down.t > 500;
    down = null;
    const r = renderer.domElement.getBoundingClientRect();
    ndc.set(((e.clientX - r.left) / r.width) * 2 - 1, -((e.clientY - r.top) / r.height) * 2 + 1);
    ray.setFromCamera(ndc, camera);
    let best = null;
    for (const p of pets) { const h = ray.intersectObject(p.root, true)[0]; if (h && (!best || h.distance < best.d)) best = { d: h.distance, pet: p }; }
    const vh = vrm && ray.intersectObject(vrm.scene, true)[0];
    if (vh && (!best || vh.distance < best.d)) best = { d: vh.distance, point: vh.point };
    if (!best) return;
    if (navigator.vibrate) navigator.vibrate(hard ? 40 : 12);
    if (best.pet) {
      const p = best.pet, name = PET_NAMES[p.sp];
      p.target = null;
      if (hard) { play(p, "hurt", true); feel("anger", `Hey! Be gentle with ${name}!`); }
      else { play(p, Math.random() < 0.5 ? "happy" : "dance", true); onSay(`${name} loves that!`, "Joy", "joy"); }
      return;
    }
    const pt = best.point, bp = (n) => bones[n] ? bones[n].getWorldPosition(tmp).clone() : null;
    const head = bp("head"), chest = bp("chest") || bp("spine"), hl = bp("leftHand"), hr = bp("rightHand");
    let zone = "legs";
    if (hl && (pt.distanceTo(hl) < 0.13 || pt.distanceTo(hr) < 0.13)) zone = "hand";
    else if (head && pt.y > head.y + 0.06) zone = "head";
    else if (head && pt.y > head.y - 0.12) zone = "face";
    else if (chest && pt.y > chest.y - 0.12 && Math.abs(pt.x) < 0.14) zone = "chest";
    else if (chest && pt.y > chest.y - 0.45 && Math.abs(pt.x) >= 0.14) zone = "arm";
    else if (chest && pt.y > chest.y - 0.3) zone = "chest";
    const [k, text] = TOUCH[zone][hard ? "hard" : "soft"];
    feel(k, text, `${hard ? "Hard" : "Soft"} touch · ${zone} · ${FEELINGS[k].label}`);
  });
  // her eyes follow your finger / the device tilt
  addEventListener("pointermove", (e) => {
    const r = renderer.domElement.getBoundingClientRect();
    const x = ((e.clientX - r.left) / r.width) * 2 - 1, y = -((e.clientY - r.top) / r.height) * 2 + 1;
    lookTarget.position.set(THREE.MathUtils.clamp(x, -2, 2) * 1.2, 1.3 + THREE.MathUtils.clamp(y, -2, 2) * 0.6, 3);
  }, { passive: true });
  addEventListener("deviceorientation", (e) => {
    if (e.gamma == null) return;
    lookTarget.position.x = THREE.MathUtils.clamp(e.gamma / 30, -1.5, 1.5);
  }, { passive: true });

  // ---- loop ----
  const clock = new THREE.Clock();
  let t = 0, blink = 2.5, talking = 0;
  const EXPR = ["happy", "angry", "sad", "relaxed", "surprised"];
  function tick() {
    requestAnimationFrame(tick);
    if (document.hidden) return;
    const dt = Math.min(clock.getDelta(), 0.05); t += dt;
    controls.update();
    pets.forEach((p) => petTick(p, dt));
    if (vrm) {
      if (feelT > 0 && (feelT -= dt) <= 0) feeling = null;
      const P = feeling ? { ...REST, ...FEELINGS[feeling].pose } : REST;
      const k = 1 - Math.exp(-dt * 7);
      for (const key in REST) cur[key] += ((P[key] ?? REST[key]) - cur[key]) * k;
      const breathe = reduce ? 0 : Math.sin(t * 1.6) * 0.012;
      const shake = feeling && P.shake && !reduce ? Math.sin(t * 40) * 0.02 : 0;
      vrm.scene.position.y = feeling && P.bounce && !reduce ? Math.abs(Math.sin(t * 6)) * 0.035 : 0;
      if (bones.leftUpperArm) {
        bones.leftUpperArm.rotation.set(0, 0, cur.armL + breathe + shake);
        bones.rightUpperArm.rotation.set(0, 0, cur.armR - breathe - shake);
        bones.leftLowerArm.rotation.set(0, -cur.foreL, 0);
        bones.rightLowerArm.rotation.set(0, cur.foreL, 0);
        bones.spine.rotation.set(cur.spine + breathe * 0.6, 0, 0);
        bones.neck.rotation.set(cur.head * 0.4, cur.turn * 0.4, 0);
        bones.head.rotation.set(cur.head * 0.6, cur.turn * 0.6, reduce ? 0 : Math.sin(t * 0.7) * 0.025);
        bones.hips.rotation.set(0, reduce ? 0 : Math.sin(t * 0.45) * 0.03, 0);
      }
      const em = vrm.expressionManager;
      if (em) {
        const want = feeling ? FEELINGS[feeling].expr : {};
        EXPR.forEach((e) => { const v = em.getValue(e) ?? 0; em.setValue(e, v + ((want[e] || 0) - v) * k); });
        blink -= dt;
        const b = blink < 0.12 && blink > 0 ? Math.sin((blink / 0.12) * Math.PI) : 0;
        if (blink <= 0) blink = 2 + Math.random() * 3.5;
        em.setValue("blink", feeling === "joy" ? 0 : b);
        // lip flap while she "talks"
        talking = Math.max(0, talking - dt);
        em.setValue("aa", talking > 0 ? Math.abs(Math.sin(t * 14)) * 0.6 : 0);
      }
      vrm.update(dt);
    }
    renderer.render(scene, camera);
  }
  tick();

  return { feel, setDark, talk: (seconds) => { talking = Math.max(talking, seconds); }, FEELINGS };
}
