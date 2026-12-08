import * as THREE from "three";

const ROUTE_COLORS = Object.freeze({
  red: "#d95545", orange: "#d96d24", yellow: "#e4bf45", green: "#4f9c68",
  blue: "#4c83b6", purple: "#8a68a6", cyan: "#42a7b5", magenta: "#bd5d91",
  pink: "#d87998", white: "#d9d9d2", black: "#343a40", gray: "#858b8d",
  grey: "#858b8d", brown: "#8a6548",
});

function randomSource(seed) {
  let state = seed >>> 0;
  return () => {
    state = (Math.imul(state, 1664525) + 1013904223) >>> 0;
    return state / 4294967296;
  };
}

function routeColor(meta) {
  const value = String(meta && meta.route_color || "orange").toLowerCase();
  return ROUTE_COLORS[value] || (value.startsWith("#") ? value : ROUTE_COLORS.orange);
}

export function createSceneMapping(sceneData, data, W2Y = null) {
  const primary = data.holds || [];
  const byId = new Map(primary.map(hold => [String(hold.id), hold]));
  const pairs = [];
  if (sceneData) {
    for (const route of sceneData.routes || []) {
      for (const hold of route.holds || []) {
        const staged = byId.get(String(hold.id));
        if (staged && hold.world_position && staged.world_radius > 0) {
          pairs.push({staged, scene: hold});
        }
      }
    }
  }
  const ratios = pairs.map(pair => pair.staged.r / pair.scene.radius)
    .filter(value => Number.isFinite(value) && value > 0);
  const scale = ratios.length ? ratios.reduce((a, b) => a + b, 0) / ratios.length : 1;
  const worldRef = pairs.length ? [0, 1, 2].map(axis =>
    pairs.reduce((sum, pair) => sum + Number(pair.scene.world_position[axis]), 0) / pairs.length) : [0, 0, 0];
  const stageRef = pairs.length ? {
    x: pairs.reduce((sum, pair) => sum + pair.staged.x, 0) / pairs.length,
    y: pairs.reduce((sum, pair) => sum + (W2Y ? W2Y(pair.staged.y) : pair.staged.y), 0) / pairs.length,
  } : {x: 540, y: 855};
  return {
    scale, worldRef, stageRef,
    point(point) {
      return new THREE.Vector3(
        stageRef.x + (Number(point[0]) - worldRef[0]) * scale,
        stageRef.y + (Number(point[1]) - worldRef[1]) * scale,
        (Number(point[2]) - worldRef[2]) * scale,
      );
    },
  };
}

export function createWallTexture() {
  const canvas = document.createElement("canvas");
  canvas.width = canvas.height = 512;
  const ctx = canvas.getContext("2d");
  const random = randomSource(5102026);
  ctx.fillStyle = "#a9a79f";
  ctx.fillRect(0, 0, 512, 512);
  const image = ctx.getImageData(0, 0, 512, 512);
  for (let i = 0; i < image.data.length; i += 4) {
    const grain = Math.floor((random() - 0.5) * 22);
    image.data[i] += grain;
    image.data[i + 1] += grain;
    image.data[i + 2] += grain;
  }
  ctx.putImageData(image, 0, 0);
  ctx.strokeStyle = "rgba(66,68,66,.24)";
  ctx.lineWidth = 2;
  ctx.beginPath();
  ctx.moveTo(0, 0); ctx.lineTo(512, 512);
  ctx.moveTo(512, 0); ctx.lineTo(0, 512);
  ctx.stroke();
  for (let y = 32; y < 512; y += 64) {
    for (let x = 32; x < 512; x += 64) {
      ctx.fillStyle = "rgba(43,47,48,.30)";
      ctx.beginPath(); ctx.arc(x, y, 2.3, 0, Math.PI * 2); ctx.fill();
      ctx.fillStyle = "rgba(220,220,211,.25)";
      ctx.beginPath(); ctx.arc(x - 0.5, y - 0.7, 1.1, 0, Math.PI * 2); ctx.fill();
    }
  }
  for (let i = 0; i < 22; i++) {
    const x = random() * 512, y = random() * 512, r = 4 + random() * 15;
    const gradient = ctx.createRadialGradient(x, y, 0, x, y, r);
    gradient.addColorStop(0, "rgba(245,244,231,.17)");
    gradient.addColorStop(1, "rgba(245,244,231,0)");
    ctx.fillStyle = gradient;
    ctx.fillRect(x - r, y - r, r * 2, r * 2);
  }
  const texture = new THREE.CanvasTexture(canvas);
  texture.wrapS = texture.wrapT = THREE.RepeatWrapping;
  texture.repeat.set(2.5, 4);
  texture.colorSpace = THREE.SRGBColorSpace;
  texture.anisotropy = 4;
  return texture;
}

export function createClimbingEnvironment({scene, stage, meta, sceneData, mapping, W2Y}) {
  const stageW = Number(stage.x1) - Number(stage.x0);
  const stageH = Number(stage.y1) - Number(stage.y0);
  const stageCX = (Number(stage.x0) + Number(stage.x1)) / 2;
  const stageCY = W2Y((Number(stage.y0) + Number(stage.y1)) / 2);
  const tiltDeg = Number(sceneData && sceneData.wall && sceneData.wall.tilt_deg || meta.wall_tilt_deg || 0);
  const tilt = THREE.MathUtils.degToRad(THREE.MathUtils.clamp(tiltDeg, -60, 60));
  const texture = createWallTexture();
  const material = new THREE.MeshStandardMaterial({
    color: 0xc2c0b7, map: texture, bumpMap: texture, bumpScale: 0.75,
    roughness: 0.91, metalness: 0,
  });
  const wall = new THREE.Mesh(new THREE.PlaneGeometry(stageW + 420, stageH + 480, 1, 1), material);
  wall.name = "DeclaredClimbingWall_Z0";
  wall.position.set(stageCX, stageCY, 0);
  wall.rotation.x = tilt;
  wall.receiveShadow = true;
  scene.add(wall);

  const seamPoints = [];
  const panelW = (stageW + 420) / 3, panelH = (stageH + 480) / 4;
  for (let i = 1; i < 3; i++) {
    const x = -(stageW + 420) / 2 + i * panelW;
    seamPoints.push(new THREE.Vector3(x, -(stageH + 480) / 2, 0),
      new THREE.Vector3(x, (stageH + 480) / 2, 0));
  }
  for (let i = 1; i < 4; i++) {
    const y = -(stageH + 480) / 2 + i * panelH;
    seamPoints.push(new THREE.Vector3(-(stageW + 420) / 2, y, 0),
      new THREE.Vector3((stageW + 420) / 2, y, 0));
  }
  const wallOffsetZ = -(mapping.stageRef.y - stageCY) * Math.tan(tilt);
  wall.position.z = wallOffsetZ;
  const seams = new THREE.LineSegments(new THREE.BufferGeometry().setFromPoints(seamPoints),
    new THREE.LineBasicMaterial({color: 0x696c6b, transparent: true, opacity: 0.24}));
  seams.position.set(stageCX, stageCY, wallOffsetZ + 0.3);
  seams.rotation.x = tilt;
  scene.add(seams);

  const mat = new THREE.Mesh(new THREE.BoxGeometry(stageW + 480, 24, 340),
    new THREE.MeshStandardMaterial({color: 0x283d4c, roughness: 0.94}));
  mat.name = "LandingMatReference";
  mat.position.set(stageCX, W2Y(Number(stage.y1)) - 150, 130);
  mat.receiveShadow = true;
  scene.add(mat);
  return {wall, mat, seams, tiltDeg, mapping, texture};
}

function shapeFromContour(hold, scaleX = 1, scaleY = 1, offsetY = 0) {
  const shape = new THREE.Shape();
  const contour = hold.contour;
  shape.moveTo((contour[0][0] - hold.x) * scaleX,
    (hold.y - contour[0][1]) * scaleY + offsetY);
  for (let i = 1; i < contour.length; i++) {
    shape.lineTo((contour[i][0] - hold.x) * scaleX,
      (hold.y - contour[i][1]) * scaleY + offsetY);
  }
  shape.closePath();
  return shape;
}

function extrudedLayer(shape, depth, bevel) {
  return new THREE.ExtrudeGeometry(shape, {
    depth, steps: 1, bevelEnabled: true, bevelSegments: 2,
    bevelThickness: Math.min(bevel, depth * 0.18),
    bevelSize: bevel, curveSegments: 1,
  });
}

export function createHoldVisual(hold, {mapping, meta, W2Y, context = false}) {
  const type = hold.type || "handhold";
  const color = hold.color_hex || (context ? "#78868b" : routeColor(meta));
  const material = new THREE.MeshStandardMaterial({
    color, roughness: 0.66, metalness: 0.02,
    emissive: new THREE.Color(color), emissiveIntensity: 0.025,
    transparent: context, opacity: context ? 0.32 : 1,
  });
  const group = new THREE.Group();
  group.name = `GRIP_Hold_${hold.id}`;
  const hasContour = Array.isArray(hold.contour) && hold.contour.length >= 3;
  let depth = hold.depth && hold.world_radius ? hold.depth * mapping.scale : hold.r * 0.46;
  depth = THREE.MathUtils.clamp(depth, 3, 42);
  if (hasContour) {
    const bevel = Math.min(2.4, hold.r * 0.055);
    let layers;
    if (type === "jug" || type === "sloper") {
      layers = [
        {scale: 1, z: 0, d: depth * 0.48},
        {scale: 0.92, z: depth * 0.43, d: depth * 0.36},
        {scale: 0.76, z: depth * 0.74, d: depth * 0.26},
      ];
    } else if (type === "undercling") {
      layers = [
        {scale: 0.92, scaleY: 0.90, offsetY: hold.r * 0.06, z: 0, d: depth * 0.62},
        {scale: 1, scaleY: 0.58, offsetY: -hold.r * 0.17, z: depth * 0.48, d: depth * 0.52},
      ];
    } else if (type === "rail" || type === "pinch") {
      layers = [
        {scale: 1, z: 0, d: depth * 0.52},
        {scale: 0.82, scaleY: 0.96, z: depth * 0.45, d: depth * 0.55},
      ];
    } else {
      layers = [{scale: 1, z: 0, d: depth}];
    }
    for (const layer of layers) {
      const shape = shapeFromContour(hold, layer.scale,
        layer.scaleY === undefined ? layer.scale : layer.scaleY, layer.offsetY || 0);
      const mesh = new THREE.Mesh(extrudedLayer(shape, layer.d, bevel), material);
      mesh.position.z = layer.z;
      mesh.castShadow = !context;
      mesh.receiveShadow = true;
      group.add(mesh);
    }
  } else {
    const geometry = new THREE.IcosahedronGeometry(hold.r, 2);
    geometry.scale(1, 0.82, depth / Math.max(1, hold.r));
    const mesh = new THREE.Mesh(geometry, material);
    mesh.position.z = depth * 0.5;
    mesh.castShadow = !context;
    group.add(mesh);
  }
  const wallPoint = hold.world_position ? mapping.point(hold.world_position) : new THREE.Vector3();
  const tilt = THREE.MathUtils.degToRad(Number(meta.wall_tilt_deg || 0));
  group.position.set(hold.x, W2Y(hold.y), wallPoint.z);
  group.rotation.x = tilt;

  const bolt = new THREE.Mesh(new THREE.CircleGeometry(Math.max(1.4, hold.r * 0.065), 16),
    new THREE.MeshStandardMaterial({color: 0x343b3d, roughness: 0.38, metalness: 0.72}));
  bolt.position.z = depth + 1.2;
  group.add(bolt);
  const boltRim = new THREE.Mesh(new THREE.TorusGeometry(Math.max(1.8, hold.r * 0.082), 0.45, 6, 18),
    new THREE.MeshStandardMaterial({color: 0x858d8d, roughness: 0.4, metalness: 0.6}));
  boltRim.position.z = depth + 1.1;
  group.add(boltRim);

  let gripEdge = null;
  if (hasContour && !context) {
    const sorted = hold.contour.slice().sort((a, b) => a[1] - b[1]);
    const count = Math.max(2, Math.floor(sorted.length / 4));
    const selected = (type === "undercling" ? sorted.slice(-count) : sorted.slice(0, count));
    const points = selected.map(point => new THREE.Vector3(point[0] - hold.x,
      hold.y - point[1], depth + 1.8));
    gripEdge = new THREE.Line(new THREE.BufferGeometry().setFromPoints(points),
      new THREE.LineBasicMaterial({color: type === "foothold" ? 0x7ee7ef : 0xffd27c,
        transparent: true, opacity: 0.95}));
    gripEdge.visible = false;
    group.add(gripEdge);
  }
  const contact2 = hold.contact || [hold.x, hold.y];
  const surfaceZ = wallPoint.z + depth * Math.cos(tilt);
  return {
    h: hold, mesh: group, material, baseScale: new THREE.Vector3(1, 1, 1),
    hasContour, x: hold.x, y: W2Y(hold.y), depth, wallZ: wallPoint.z,
    surfaceZ, gripEdge,
    contact: {x: contact2[0], y: W2Y(contact2[1]) - depth * Math.sin(tilt), z: surfaceZ},
  };
}

/**
 * Similarity (scale + translation, no rotation) from GRIP source pixels to the
 * animation stage, fitted on the holds themselves. The stage fit in gen_anim.py
 * is such a transform, so >= 2 distinct holds recover it exactly; the median of
 * pairwise ratios keeps a single bad hold from skewing the wall photo.
 */
export function fitSourceToStage(holds, W2Y) {
  const pts = (holds || []).filter(h => h && Array.isArray(h.source_pixel) && h.source_pixel.length >= 2
    && Number.isFinite(Number(h.x)) && Number.isFinite(Number(h.y)));
  if (pts.length < 2) return null;
  const sx = [], sy = [];
  for (let i = 0; i < pts.length; i++) for (let j = i + 1; j < pts.length; j++) {
    const dx = pts[i].source_pixel[0] - pts[j].source_pixel[0];
    const dy = pts[i].source_pixel[1] - pts[j].source_pixel[1];
    if (Math.abs(dx) > 40) sx.push((pts[i].x - pts[j].x) / dx);
    if (Math.abs(dy) > 40) {
      const a = W2Y ? W2Y(pts[i].y) : pts[i].y, b = W2Y ? W2Y(pts[j].y) : pts[j].y;
      sy.push((a - b) / -dy);
    }
  }
  const med = v => { if (!v.length) return NaN; v.sort((a, b) => a - b); const m = v.length >> 1; return v.length % 2 ? v[m] : (v[m - 1] + v[m]) / 2; };
  const scale = med(sx.concat(sy));
  if (!Number.isFinite(scale) || scale <= 0) return null;
  const txs = pts.map(h => h.x - h.source_pixel[0] * scale);
  const tys = pts.map(h => (W2Y ? W2Y(h.y) : h.y) + h.source_pixel[1] * scale);
  const tx = med(txs), top = med(tys);   // stage Y of source row v is top - v * scale
  return {scale, tx, top, samples: pts.length,
    x(u) { return u * scale + tx; },
    y(v) { return top - v * scale; }};
}

/**
 * The real gym wall as one textured plane on the declared wall plane.
 * Corners are the source frame corners mapped through the hold fit, so every
 * GRIP hold sits on its own pixels. Appearance only: a 2.5D scene still has no
 * measured depth, which the orbit views must not pretend otherwise.
 */
export function createPhotoWall({scene, sceneData, fit, loader, url}) {
  const [fw, fh] = (sceneData.camera && sceneData.camera.image_size) || [2160, 3840];
  if (!fit) throw new Error("墙面照片需要 >=2 个带 source_pixel 的岩点来拟合舞台变换");
  const x0 = fit.x(0), x1 = fit.x(fw), yTop = fit.y(0), yBottom = fit.y(fh);
  // 3x3 plane: the exact photo is the centre cell. Sideways the empty wall is
  // mirrored into "more wall" when a wide or orbiting camera looks past the
  // phone frame's edge (no climber in the photo, so the mirror reads as wall);
  // the top/bottom thirds are covered by the stretched edge rows (see below).
  const w = x1 - x0, h = yTop - yBottom;
  const X0 = x0 - w, X1 = x1 + w, YB = yBottom - h, YT = yTop + h;
  const geometry = new THREE.BufferGeometry();
  const z = -1.2;                       // just behind the hold bases (wall front = 0)
  geometry.setAttribute("position", new THREE.BufferAttribute(new Float32Array([
    X0, YB, z, X1, YB, z, X1, YT, z, X0, YT, z]), 3));
  geometry.setAttribute("uv", new THREE.BufferAttribute(new Float32Array([-1, -1, 2, -1, 2, 2, -1, 2]), 2));
  geometry.setIndex([0, 1, 2, 0, 2, 3]);
  geometry.computeVertexNormals();
  const material = new THREE.MeshStandardMaterial({color: 0xffffff, roughness: 0.96, metalness: 0});
  const mesh = new THREE.Mesh(geometry, material);
  mesh.name = "RealWallPhoto_Plane";
  mesh.receiveShadow = true;
  return loader.loadAsync(url).then(texture => {
    texture.colorSpace = THREE.SRGBColorSpace;
    texture.anisotropy = 4;
    texture.flipY = true;
    // sideways the empty wall mirrors into "more wall"; vertically the edge rows
    // are stretched (a mirrored mat band under the real one read as a second floor)
    texture.wrapS = THREE.MirroredRepeatWrapping;
    texture.wrapT = THREE.ClampToEdgeWrapping;
    material.map = texture;
    material.needsUpdate = true;
    scene.add(mesh);
    return mesh;
  });
}
