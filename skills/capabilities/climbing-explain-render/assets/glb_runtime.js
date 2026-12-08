import * as THREE from "three";

/*
 * MakeHuman / CharacterCreator runtime for the climbing explainer.
 *
 * This is deliberately a direction retargeter, not a 3D motion-capture claim.
 * COCO supplies image-plane directions; base_body.joints.json supplies the
 * metric MakeHuman rest directions. Every Armature keeps its own bones, skin,
 * morphs and rest transforms. Each update starts from rest, so arbitrary seeks
 * do not depend on previously rendered frames.
 */

export const RETARGET_SPEC = Object.freeze([
  {bone: "pelvis", restFrom: "pelvis", restTo: "neck_01", direction: "torso"},
  {bone: "spine_01", restFrom: "spine_01", restTo: "spine_02", direction: "torso"},
  {bone: "spine_02", restFrom: "spine_02", restTo: "spine_03", direction: "torso"},
  {bone: "spine_03", restFrom: "spine_03", restTo: "neck_01", direction: "torso"},
  {bone: "neck_01", restFrom: "neck_01", restTo: "head", direction: "neck"},
  {bone: "head", restFrom: "neck_01", restTo: "head", direction: "neck"},
  {bone: "upperarm_l", restFrom: "upperarm_l", restTo: "lowerarm_l", direction: "upperarm_l"},
  {bone: "lowerarm_l", restFrom: "lowerarm_l", restTo: "hand_l", direction: "lowerarm_l"},
  {bone: "hand_l", restFrom: "hand_l", restTo: "middle_01_l", direction: "hand_l"},
  {bone: "upperarm_r", restFrom: "upperarm_r", restTo: "lowerarm_r", direction: "upperarm_r"},
  {bone: "lowerarm_r", restFrom: "lowerarm_r", restTo: "hand_r", direction: "lowerarm_r"},
  {bone: "hand_r", restFrom: "hand_r", restTo: "middle_01_r", direction: "hand_r"},
  {bone: "thigh_l", restFrom: "thigh_l", restTo: "calf_l", direction: "thigh_l"},
  {bone: "calf_l", restFrom: "calf_l", restTo: "foot_l", direction: "calf_l"},
  {bone: "foot_l", restFrom: "foot_l", restTo: "ball_l", direction: "foot_l"},
  {bone: "thigh_r", restFrom: "thigh_r", restTo: "calf_r", direction: "thigh_r"},
  {bone: "calf_r", restFrom: "calf_r", restTo: "foot_r", direction: "calf_r"},
  {bone: "foot_r", restFrom: "foot_r", restTo: "ball_r", direction: "foot_r"},
]);

const COCO = Object.freeze({nose: 0, ls: 5, rs: 6, le: 7, re: 8,
  lw: 9, rw: 10, lh: 11, rh: 12, lk: 13, rk: 14, la: 15, ra: 16});

export const POSITION_BINDINGS = Object.freeze({
  upperarm_l: COCO.ls, lowerarm_l: COCO.le, hand_l: COCO.lw,
  upperarm_r: COCO.rs, lowerarm_r: COCO.re, hand_r: COCO.rw,
  thigh_l: COCO.lh, calf_l: COCO.lk, foot_l: COCO.la,
  thigh_r: COCO.rh, calf_r: COCO.rk, foot_r: COCO.ra,
});

/** Hierarchical two-bone chains. Only root heads are translated to P. */
export const TWO_BONE_IK_SPECS = Object.freeze([
  {name: "left_arm", root: "upperarm_l", joint: "lowerarm_l", end: "hand_l"},
  {name: "right_arm", root: "upperarm_r", joint: "lowerarm_r", end: "hand_r"},
  {name: "left_leg", root: "thigh_l", joint: "calf_l", end: "foot_l"},
  {name: "right_leg", root: "thigh_r", joint: "calf_r", end: "foot_r"},
]);

const IK_SEGMENT_CHILD = Object.freeze({
  upperarm_l: "lowerarm_l", lowerarm_l: "hand_l",
  upperarm_r: "lowerarm_r", lowerarm_r: "hand_r",
  thigh_l: "calf_l", calf_l: "foot_l",
  thigh_r: "calf_r", calf_r: "foot_r",
});

/** Real solved P anchors in scene-pixel units, including the contact-aligned h wrists/ankles. */
export function makeJointTargets(points, valid, targetZ = 24, depths = null, contactTargets = null) {
  const targets = {};
  for (const [bone, index] of Object.entries(POSITION_BINDINGS)) {
    const point = posePoint(points, valid, index);
    const contact = contactTargets && contactTargets[bone];
    if (contact) {
      targets[bone] = new THREE.Vector3(contact.x, contact.y, contact.z);
    } else if (point) {
      targets[bone] = new THREE.Vector3(point.x, point.y,
        depths && Number.isFinite(depths[bone]) ? depths[bone] : targetZ);
    }
  }
  return targets;
}

export function computeDepthPosture(points, valid, contacts = []) {
  const depths = {
    upperarm_l: 44, lowerarm_l: 38, hand_l: 34,
    upperarm_r: 44, lowerarm_r: 38, hand_r: 34,
    thigh_l: 42, calf_l: 30, foot_l: 34,
    thigh_r: 42, calf_r: 30, foot_r: 34,
  };
  const contactTargets = {};
  const bindings = {lh: "hand_l", rh: "hand_r", lf: "foot_l", rf: "foot_r"};
  for (const contact of contacts || []) {
    const bone = bindings[contact.limb];
    if (!bone || !contact.hold) continue;
    const clearance = contact.limb[1] === "h" ? 3 : 8;
    const point = posePoint(points, valid, POSITION_BINDINGS[bone]);
    if (!point) continue;
    contactTargets[bone] = {x: point.x, y: point.y, z: contact.z + clearance};
    depths[bone] = contact.z + clearance;
    if (contact.limb === "lh") depths.lowerarm_l = (44 + contact.z) / 2;
    if (contact.limb === "rh") depths.lowerarm_r = (44 + contact.z) / 2;
    if (contact.limb === "lf") depths.calf_l = (42 + contact.z) / 2;
    if (contact.limb === "rf") depths.calf_r = (42 + contact.z) / 2;
  }
  return {hipZ: 42, shoulderZ: 44, depths, contactTargets,
    method: "contact-surface Z + conservative image-plane depth分层; not measured 3D depth"};
}

function finiteArray3(value) {
  return Array.isArray(value) && value.length >= 3 &&
    value.slice(0, 3).every(component => Number.isFinite(Number(component)));
}

function restVector(joints, from, to) {
  const a = joints[from], b = joints[to];
  if (!finiteArray3(a) || !finiteArray3(b)) {
    throw new Error(`关节 sidecar 缺少 ${from}/${to} 的有限米制坐标`);
  }
  const result = new THREE.Vector3().subVectors(
    new THREE.Vector3(Number(b[0]), Number(b[1]), Number(b[2])),
    new THREE.Vector3(Number(a[0]), Number(a[1]), Number(a[2])));
  if (result.lengthSq() < 1e-10) throw new Error(`rest 方向为零：${from} → ${to}`);
  return result.normalize();
}

function restPoint(joints, name) {
  const value = joints[name];
  if (!finiteArray3(value)) throw new Error(`关节 sidecar 缺少 ${name}`);
  return new THREE.Vector3(Number(value[0]), Number(value[1]), Number(value[2]));
}

function median(values) {
  if (!values.length) return NaN;
  values.sort((a, b) => a - b);
  const middle = Math.floor(values.length / 2);
  return values.length % 2 ? values[middle] : (values[middle - 1] + values[middle]) / 2;
}

function percentile(values, fraction) {
  if (!values.length) return NaN;
  values.sort((a, b) => a - b);
  return values[Math.min(values.length - 1, Math.floor(values.length * fraction))];
}

function rawPoint(frame, index) {
  const point = frame && frame.k && frame.k[index];
  return Array.isArray(point) && Number.isFinite(Number(point[0])) &&
    Number.isFinite(Number(point[1])) ? point : null;
}

function rawMid(frame, a, b) {
  const pa = rawPoint(frame, a), pb = rawPoint(frame, b);
  return pa && pb ? [(Number(pa[0]) + Number(pb[0])) / 2,
    (Number(pa[1]) + Number(pb[1])) / 2] : null;
}

function rawDistance(frame, a, b) {
  const pa = rawPoint(frame, a), pb = rawPoint(frame, b);
  return pa && pb ? Math.hypot(Number(pa[0]) - Number(pb[0]), Number(pa[1]) - Number(pb[1])) : null;
}

function restDistance(joints, from, to) {
  return restPoint(joints, from).distanceTo(restPoint(joints, to));
}

/** Display pixels per MakeHuman metre, fixed for the whole clip. */
export function computeDisplayUnit(frames, joints) {
  const lengths = [];
  for (const frame of frames || []) {
    const shoulders = rawMid(frame, COCO.ls, COCO.rs);
    const hips = rawMid(frame, COCO.lh, COCO.rh);
    if (!shoulders || !hips) continue;
    const length = Math.hypot(shoulders[0] - hips[0], shoulders[1] - hips[1]);
    if (Number.isFinite(length) && length > 1) lengths.push(length);
  }
  const medianTorso = median(lengths);
  const restTorso = Math.abs(restPoint(joints, "neck_01").y - restPoint(joints, "pelvis").y);
  if (!Number.isFinite(medianTorso) || !Number.isFinite(restTorso) || restTorso < 1e-6) {
    throw new Error("无法由 COCO 躯干中位长度和 neck_01.y-pelvis.y 确定 UNIT");
  }
  const torsoUnit = medianTorso / restTorso;
  const limbRatios = [];
  const restArm = restDistance(joints, "upperarm_l", "lowerarm_l") +
    restDistance(joints, "lowerarm_l", "hand_l");
  const restLeg = restDistance(joints, "thigh_l", "calf_l") +
    restDistance(joints, "calf_l", "foot_l");
  for (const frame of frames || []) {
    for (const [shoulder, elbow, wrist] of [[COCO.ls, COCO.le, COCO.lw], [COCO.rs, COCO.re, COCO.rw]]) {
      const upper = rawDistance(frame, shoulder, elbow), lower = rawDistance(frame, elbow, wrist);
      if (upper > 1 && lower > 1) limbRatios.push((upper + lower) / restArm);
    }
    for (const [hip, knee, ankle] of [[COCO.lh, COCO.lk, COCO.la], [COCO.rh, COCO.rk, COCO.ra]]) {
      const thigh = rawDistance(frame, hip, knee), calf = rawDistance(frame, knee, ankle);
      if (thigh > 1 && calf > 1) limbRatios.push((thigh + calf) / restLeg);
    }
  }
  const limbUnit = percentile(limbRatios, 0.85);
  const unit = Number.isFinite(limbUnit) && limbUnit > 0 ? Math.max(torsoUnit, limbUnit) : torsoUnit;
  if (!Number.isFinite(unit) || unit <= 0) throw new Error("UNIT 必须是有限正数");
  return {unit, torsoUnit, limbUnit, medianTorso, restTorso,
    unitMethod: "max(torso_unit, p85_full_limb_ratio)", sampleCount: lengths.length};
}

function posePoint(points, valid, index) {
  return valid[index] && points[index] ? points[index] : null;
}

function poseMid(points, valid, a, b) {
  const pa = posePoint(points, valid, a), pb = posePoint(points, valid, b);
  return pa && pb ? new THREE.Vector3().addVectors(pa, pb).multiplyScalar(0.5) : null;
}

function directionBetween(a, b) {
  if (!a || !b) return null;
  const result = new THREE.Vector3().subVectors(b, a);
  return result.lengthSq() > 1e-8 ? result.normalize() : null;
}

/**
 * Analytic fixed-length two-bone IK in any consistent world/unit space.
 *
 * The observed COCO elbow/knee is a bend-side reference, not a position to
 * stretch toward.  The returned endEffector is clamped to the annulus of
 * reachable targets; residual is therefore honest and normally zero only for
 * reachable targets.  No state is retained between calls.
 */
export function solveTwoBoneIK(root, target, firstLength, secondLength, bendReference = null) {
  if (![firstLength, secondLength].every(value => Number.isFinite(value) && value > 0)) {
    throw new Error("双段 IK 骨长必须是有限正数");
  }
  const resultRoot = root.clone();
  const offset = target.clone().sub(resultRoot);
  const rawDistance = offset.length();
  const minReach = Math.abs(firstLength - secondLength);
  const maxReach = firstLength + secondLength;
  const epsilon = 1e-8;
  const clampedDistance = Math.min(maxReach, Math.max(minReach, rawDistance));
  let axis;
  if (rawDistance > epsilon) axis = offset.multiplyScalar(1 / rawDistance);
  else axis = new THREE.Vector3(1, 0, 0);

  let bend = bendReference ? bendReference.clone().sub(resultRoot) : null;
  if (bend) bend.addScaledVector(axis, -bend.dot(axis));
  if (!bend || bend.lengthSq() < epsilon) {
    bend = new THREE.Vector3(-axis.y, axis.x, 0);
    if (bend.lengthSq() < epsilon) bend.set(0, 1, 0);
  }
  bend.normalize();

  /* Cosine rule: projection of segment one on root→target, then its height. */
  const denominator = 2 * Math.max(clampedDistance, epsilon);
  const along = (firstLength * firstLength - secondLength * secondLength +
    clampedDistance * clampedDistance) / denominator;
  const height = Math.sqrt(Math.max(0, firstLength * firstLength - along * along));
  const joint = resultRoot.clone().addScaledVector(axis, along).addScaledVector(bend, height);
  const endEffector = resultRoot.clone().addScaledVector(axis, clampedDistance);
  const residual = endEffector.distanceTo(target);
  let status = "reachable";
  if (rawDistance > maxReach + epsilon) status = "too_far";
  else if (rawDistance < minReach - epsilon) status = "too_close";
  return {root: resultRoot, joint, endEffector, residual, status,
    targetDistance: rawDistance, clampedDistance, minReach, maxReach};
}

/** Build absolute, image-plane target directions for one solved COCO frame. */
export function makeTargetDirections(points, valid) {
  const hipMid = poseMid(points, valid, COCO.lh, COCO.rh);
  const shoulderMid = poseMid(points, valid, COCO.ls, COCO.rs);
  const torso = directionBetween(hipMid, shoulderMid);
  const nose = posePoint(points, valid, COCO.nose);
  const measuredNeck = directionBetween(shoulderMid, nose);
  /* A projected nose below raised shoulders must not fold the neck through the chest. */
  let neck = torso ? torso.clone() : measuredNeck;
  if (torso && measuredNeck && measuredNeck.dot(torso) > 0.25) {
    neck = torso.clone().lerp(measuredNeck, 0.35).normalize();
  }
  return {
    torso, neck,
    upperarm_l: directionBetween(posePoint(points, valid, COCO.ls), posePoint(points, valid, COCO.le)),
    lowerarm_l: directionBetween(posePoint(points, valid, COCO.le), posePoint(points, valid, COCO.lw)),
    hand_l: directionBetween(posePoint(points, valid, COCO.le), posePoint(points, valid, COCO.lw)),
    upperarm_r: directionBetween(posePoint(points, valid, COCO.rs), posePoint(points, valid, COCO.re)),
    lowerarm_r: directionBetween(posePoint(points, valid, COCO.re), posePoint(points, valid, COCO.rw)),
    hand_r: directionBetween(posePoint(points, valid, COCO.re), posePoint(points, valid, COCO.rw)),
    thigh_l: directionBetween(posePoint(points, valid, COCO.lh), posePoint(points, valid, COCO.lk)),
    calf_l: directionBetween(posePoint(points, valid, COCO.lk), posePoint(points, valid, COCO.la)),
    thigh_r: directionBetween(posePoint(points, valid, COCO.rh), posePoint(points, valid, COCO.rk)),
    calf_r: directionBetween(posePoint(points, valid, COCO.rk), posePoint(points, valid, COCO.ra)),
  };
}

/** One independent GLB Armature. No skeleton is borrowed from another GLB. */
export class MakeHumanRig {
  constructor(root, joints, label) {
    this.root = root;
    this.label = label;
    this.bones = new Map();
    this.restLocal = new Map();
    root.updateMatrixWorld(true);
    root.traverse(object => {
      if (!object.isBone) return;
      this.bones.set(object.name, object);
      this.restLocal.set(object, {
        quaternion: object.quaternion.clone(), position: object.position.clone(), scale: object.scale.clone(),
      });
    });
    if (this.bones.size < 18) throw new Error(`${label} 未保留完整 MakeHuman Armature（bones=${this.bones.size}）`);
    this.targets = RETARGET_SPEC.map(spec => {
      const bone = this.bones.get(spec.bone);
      if (!bone) throw new Error(`${label} 缺少必需骨骼 ${spec.bone}`);
      const restWorldQuaternion = bone.getWorldQuaternion(new THREE.Quaternion());
      return {...spec, bone, restDirection: restVector(joints, spec.restFrom, spec.restTo),
        restWorldQuaternion, restWorldInverse: restWorldQuaternion.clone().invert()};
    });
    this.targetByName = new Map(this.targets.map(target => [target.bone.name, target]));
  }
  resetToRest() {
    for (const [bone, rest] of this.restLocal) {
      bone.quaternion.copy(rest.quaternion);
      bone.position.copy(rest.position);
      bone.scale.copy(rest.scale);
    }
    this.root.updateMatrixWorld(true);
  }

  applyDirection(target, desired) {
    if (!desired) return false;
    const bone = target.bone;
    const world = new THREE.Quaternion(), parentWorld = new THREE.Quaternion();
    const delta = new THREE.Quaternion(), restToCurrent = new THREE.Quaternion();
    const currentDirection = new THREE.Vector3();
    bone.updateWorldMatrix(true, false);
    bone.getWorldQuaternion(world);
    /* restDir → currentDir → desiredDir, including all parent transforms. */
    restToCurrent.copy(world).multiply(target.restWorldInverse);
    currentDirection.copy(target.restDirection).applyQuaternion(restToCurrent).normalize();
    delta.setFromUnitVectors(currentDirection, desired);
    const desiredWorld = delta.clone().multiply(world);
    if (bone.parent) bone.parent.getWorldQuaternion(parentWorld);
    else parentWorld.identity();
    bone.quaternion.copy(parentWorld.invert().multiply(desiredWorld));
    bone.updateMatrix();
    bone.updateWorldMatrix(false, true);
    return true;
  }

  bindRootHead(bone, jointTarget) {
    if (!jointTarget || !bone.parent) return false;
    /* Only shoulder/hip roots are bound. Child offsets remain their rest lengths. */
    bone.parent.updateWorldMatrix(true, false);
    bone.position.copy(bone.parent.worldToLocal(jointTarget.clone()));
    bone.updateMatrix();
    bone.updateWorldMatrix(false, true);
    return true;
  }

  aimBoneAtWorldPoint(bone, child, point) {
    bone.updateWorldMatrix(true, false);
    child.updateWorldMatrix(true, false);
    const rootPosition = bone.getWorldPosition(new THREE.Vector3());
    const childPosition = child.getWorldPosition(new THREE.Vector3());
    const current = childPosition.sub(rootPosition);
    const desired = point.clone().sub(rootPosition);
    if (current.lengthSq() < 1e-12 || desired.lengthSq() < 1e-12) return false;
    current.normalize(); desired.normalize();
    const world = bone.getWorldQuaternion(new THREE.Quaternion());
    const desiredWorld = new THREE.Quaternion().setFromUnitVectors(current, desired).multiply(world);
    const parentWorld = bone.parent ?
      bone.parent.getWorldQuaternion(new THREE.Quaternion()) : new THREE.Quaternion();
    bone.quaternion.copy(parentWorld.invert().multiply(desiredWorld));
    bone.updateMatrix();
    bone.updateWorldMatrix(false, true);
    return true;
  }

  applyGripPose(activeLimbs = []) {
    const active = new Set(activeLimbs);
    let updated = 0;
    for (const [side, limb] of [["l", "lh"], ["r", "rh"]]) {
      const gripping = active.has(limb);
      for (const finger of ["index", "middle", "ring", "pinky"]) {
        for (let segment = 1; segment <= 3; segment++) {
          const bone = this.bones.get(`${finger}_0${segment}_${side}`);
          if (!bone) continue;
          const rest = this.restLocal.get(bone);
          const flexion = gripping ? [0.38, 0.58, 0.38][segment - 1] : 0.06;
          const rotation = new THREE.Quaternion().setFromAxisAngle(
            new THREE.Vector3(1, 0, 0), flexion);
          bone.quaternion.copy(rest.quaternion).multiply(rotation);
          bone.updateMatrix();
          updated++;
        }
      }
    }
    this.root.updateMatrixWorld(true);
    this.lastGrip = {mode: "contact_half_crimp", activeLimbs: [...active], updated,
      evidence: "GRIP contact on/off only; finger flexion is an instructional preset, not tracked finger motion"};
    return updated;
  }

  applyDirections(directions, jointTargets = {}) {
    this.resetToRest();
    let applied = 0;
    this.lastPositionBindings = 0;
    this.lastIkResults = {};
    this.lastRestSegmentLengths = {};

    /* Establish torso first, then bind the four hierarchical shoulder/hip roots. */
    for (const target of this.targets) {
      if (target.direction === "torso" || target.direction === "neck") {
        if (this.applyDirection(target, directions[target.direction])) applied++;
      }
    }
    for (const spec of TWO_BONE_IK_SPECS) {
      const bone = this.bones.get(spec.root);
      if (this.bindRootHead(bone, jointTargets[spec.root])) this.lastPositionBindings++;
    }
    this.root.updateMatrixWorld(true);

    /* Rest offsets are measured after root binding but before any limb rotation. */
    for (const [name, childName] of Object.entries(IK_SEGMENT_CHILD)) {
      const bone = this.bones.get(name), child = this.bones.get(childName);
      const a = bone.getWorldPosition(new THREE.Vector3());
      const b = child.getWorldPosition(new THREE.Vector3());
      this.lastRestSegmentLengths[name] = a.distanceTo(b);
    }

    for (const spec of TWO_BONE_IK_SPECS) {
      const rootBone = this.bones.get(spec.root);
      const jointBone = this.bones.get(spec.joint);
      const endBone = this.bones.get(spec.end);
      const rootTarget = jointTargets[spec.root];
      const jointReference = jointTargets[spec.joint];
      const endTarget = jointTargets[spec.end];
      if (rootTarget && jointReference && endTarget) {
        const solved = solveTwoBoneIK(rootTarget, endTarget,
          this.lastRestSegmentLengths[spec.root], this.lastRestSegmentLengths[spec.joint],
          jointReference);
        if (this.aimBoneAtWorldPoint(rootBone, jointBone, solved.joint)) applied++;
        if (this.aimBoneAtWorldPoint(jointBone, endBone, solved.endEffector)) applied++;
        this.lastIkResults[spec.name] = {...solved, name: spec.name,
          rootName: spec.root, jointName: spec.joint, end: spec.end};
      } else {
        /* Partial COCO evidence falls back to direction-only for the available bones. */
        for (const name of [spec.root, spec.joint]) {
          const target = this.targetByName.get(name);
          if (this.applyDirection(target, directions[target.direction])) applied++;
        }
      }
    }

    /* Hand aim remains evidence-based; feet deliberately inherit calf rotation. */
    for (const name of ["hand_l", "hand_r"]) {
      const target = this.targetByName.get(name);
      if (this.applyDirection(target, directions[target.direction])) applied++;
    }
    this.root.updateMatrixWorld(true);
    return applied;
  }
}

/* Facial detail targets fragment this base Body; keep its stable male rest head shape. */
const FACE_STYLE = Object.freeze({});

function applyMaleMorph(root, role) {
  let meshes = 0;
  root.traverse(object => {
    if (!object.isMesh) return;
    /* Source hair/eyebrow/eyelash cards produce transparent-sheet fragments in rear close-ups. */
    if (role === "hair" || (role === "body" &&
        (["Eyebrows", "Eyelashes", "Teeth", "Tongue"].includes(object.name) || object.name.startsWith("Eyes")))) {
      object.visible = false;
    }
    object.frustumCulled = false;
    const materials = Array.isArray(object.material) ? object.material : [object.material];
    for (const material of materials) if (material) {
      material.side = THREE.DoubleSide;
      /* Keep fitted clothes/hair in front without disabling normal depth testing. */
      material.polygonOffset = role === "body";
      if (role === "body") { material.polygonOffsetFactor = 1; material.polygonOffsetUnits = 1; }
      const materialName = String(material.name || "");
      if (role === "body" && materialName === "Skin") material.color.set(0xd8a184); // warm tint
      if (role === "body" && ["Eyebrow", "Eyelash"].includes(materialName)) {
        material.color.set(0x151519);
      }
      if (role === "body" && materialName === "Iris") material.color.set(0x2a211d);
    }
    const dictionary = object.morphTargetDictionary;
    if (dictionary && Object.prototype.hasOwnProperty.call(dictionary, "gender_male")) {
      /* The CharacterCreator GLB stores every default weight as 1. Apply explicit male body, not 92 simultaneous morphs. */
      object.morphTargetInfluences.fill(0);
      if (Object.prototype.hasOwnProperty.call(dictionary, "gender_female")) {
        object.morphTargetInfluences[dictionary.gender_female] = 0;
      }
      object.morphTargetInfluences[dictionary.gender_male] = 1;
      /* Restrained facial styling only; this is not an ethnicity reconstruction claim. */
      for (const [name, weight] of Object.entries(FACE_STYLE)) {
        if (Object.prototype.hasOwnProperty.call(dictionary, name)) {
          object.morphTargetInfluences[dictionary[name]] = weight;
        }
      }
      meshes++;
    }
  });
  return meshes;
}

function addStableHairCap(bodyRig) {
  const head = bodyRig.bones.get("head");
  if (!head) throw new Error("无法为 head bone 添加稳定发帽");
  head.updateWorldMatrix(true, false);
  const cap = new THREE.Mesh(
    new THREE.SphereGeometry(1, 32, 18, 0, Math.PI * 2, 0, Math.PI * 0.82),
    new THREE.MeshStandardMaterial({name: "StableNearBlackHair", color: 0x0d1014,
      roughness: 0.88, metalness: 0, side: THREE.DoubleSide}));
  cap.name = "StableNearBlackHairCap";
  cap.frustumCulled = false;
  /* Build in rest-model metres, then convert into the head bone's local frame. */
  const restCenter = new THREE.Vector3(0, 1.5925, -0.015);
  cap.position.copy(head.worldToLocal(restCenter));
  cap.quaternion.copy(head.getWorldQuaternion(new THREE.Quaternion()).invert());
  const headScale = head.getWorldScale(new THREE.Vector3());
  cap.scale.set(0.105 / headScale.x, 0.120 / headScale.y, 0.105 / headScale.z);
  cap.userData.appearanceRole = "stable_near_black_hair_cap";
  head.add(cap);
  return cap;
}

async function fetchJSON(url, label) {
  let response;
  try {
    response = await fetch(url, {cache: "no-store"});
  } catch (error) {
    throw new Error(`${label} 请求失败 (${url})：${error && error.message ? error.message : error}`);
  }
  if (!response.ok) throw new Error(`${label} HTTP ${response.status} (${url})`);
  try {
    return await response.json();
  } catch (error) {
    throw new Error(`${label} 不是有效 JSON (${url})：${error && error.message ? error.message : error}`);
  }
}

async function loadGLB(loader, url, label) {
  try {
    return await loader.loadAsync(url);
  } catch (error) {
    throw new Error(`${label} GLB 加载失败 (${url})：${error && error.message ? error.message : error}`);
  }
}

export class ClimbingGLBRuntime {
  constructor({scene, config, sceneData, joints, assets, scaleInfo}) {
    this.scene = scene;
    this.config = config;
    this.sceneData = sceneData;
    this.joints = joints;
    this.assets = assets;
    this.scaleInfo = scaleInfo;
    this.cleanSingleRig = !!config.character.cleanSingleRig;
    this.group = new THREE.Group();
    this.group.name = this.cleanSingleRig ? "Blender_CleanSingleRig_Climber" : "MakeHuman_PrebuiltGLB_FiveIndependentArmatures";
    this.group.rotation.y = this.cleanSingleRig ? 0 : Math.PI;
    this.group.scale.setScalar(scaleInfo.unit);
    this.group.visible = false;
    this.restPelvis = restPoint(joints, "pelvis");
    this.rigs = assets.map(asset => new MakeHumanRig(asset.gltf.scene, joints, asset.role));
    this.maleMorphMeshes = 0;
    for (const asset of assets) {
      asset.gltf.scene.userData.climbingRole = asset.role;
      asset.gltf.scene.traverse(object => {
        if (object.isMesh) {
          object.castShadow = true;
          object.receiveShadow = false;
        }
      });
      if (!this.cleanSingleRig) {
        this.maleMorphMeshes += applyMaleMorph(asset.gltf.scene, asset.role);
        if (asset.role === "body") this.stableHairCap = addStableHairCap(this.rigs[0]);
      }
      this.group.add(asset.gltf.scene);
    }
    this.scene.add(this.group);
    this.lastTime = 0;
    this.lastApplied = 0;
    this.lastPositionBindings = 0;
    this.lastJointErrorsPx = {byArmature: {}, maxPx: 0, meanPx: 0};
    this.lastIkResidualPx = {byArmature: {}, max: 0, mean: 0, maxPx: 0, meanPx: 0};
    this.lastSegmentLengthErrorPct = {byArmature: {}, max: 0, mean: 0};
    this.lastRestSegmentLengthPx = {byArmature: {}};
    this.lastIkChains = {};
    this.lastContactReachability = {reachable: 0, total: 0, rate: 0, residualTolerancePx: 1};
    this.lastDepthModel = null;
    this.lastGrip = null;
    this.appearance = this.cleanSingleRig ? {
      style: "Blender baked warm East Asian male with fitted near-black scalp",
      skinTint: "#d8a184", hair: "Blender fitted scalp #0d1014",
      source: "blender_prepare_climber.py", backFacingBaked: true,
      baseMeshExactlyMatchedToUser: false,
    } : {
      style: "warm-toned male; stable base head shape; no fragment-prone facial detail morphs",
      skinTint: "#d8a184", hair: "stable opaque near-black cap #0d1014 attached to GLB head bone",
      hairSourceCardsHidden: true, transparentFacialCardsHidden: true, hairCapBone: "head",
      faceMorphs: {...FACE_STYLE}, faceDetailDisabledForStability: true, ethnicityReconstruction: false,
      note: "风格化外观调整，不是精确族群、身份或体型重建",
    };
  }

  update(time, points, valid, contacts = [], activeLimbs = []) {
    const directions = makeTargetDirections(points, valid);
    const posture = computeDepthPosture(points, valid, contacts);
    const jointTargets = makeJointTargets(points, valid, 24, posture.depths, posture.contactTargets);
    const hipMid = poseMid(points, valid, COCO.lh, COCO.rh);
    const shoulderMid = poseMid(points, valid, COCO.ls, COCO.rs);
    const anchor = hipMid || shoulderMid || new THREE.Vector3();
    const restOffset = this.restPelvis.clone().multiplyScalar(this.scaleInfo.unit)
      .applyQuaternion(this.group.quaternion);
    /* Carrier yaw is included before any parent.worldToLocal position binding. */
    this.group.position.set(anchor.x - restOffset.x, anchor.y - restOffset.y, posture.hipZ - restOffset.z);
    this.group.updateMatrixWorld(true);
    this.lastApplied = 0;
    this.lastPositionBindings = 0;
    for (const rig of this.rigs) {
      this.lastApplied += rig.applyDirections(directions, jointTargets);
      rig.applyGripPose(activeLimbs);
      this.lastPositionBindings += rig.lastPositionBindings;
    }
    this.group.updateMatrixWorld(true);
    this.lastJointErrorsPx = this.measureJointErrors(jointTargets);
    this.measureIkDiagnostics();
    this.lastDepthModel = posture;
    this.lastGrip = this.rigs[0] && this.rigs[0].lastGrip;
    this.lastTime = Number(time) || 0;
  }

  measureIkDiagnostics() {
    const residualByArmature = {}, segmentByArmature = {}, restByArmature = {};
    const chainsByArmature = {}, reachByArmature = {};
    let residualMax = 0, residualSum = 0, residualCount = 0;
    let segmentMax = 0, segmentSum = 0, segmentCount = 0;
    let reachable = 0, total = 0;
    for (const rig of this.rigs) {
      const residuals = {}, segments = {}, rests = {}, chains = {};
      let rigReachable = 0, rigTotal = 0;
      for (const [chainName, result] of Object.entries(rig.lastIkResults || {})) {
        const residual = result.residual;
        residuals[result.end] = Number(residual.toFixed(6));
        residualMax = Math.max(residualMax, residual); residualSum += residual; residualCount++;
        const isReachable = residual <= 1;
        if (isReachable) { reachable++; rigReachable++; }
        total++; rigTotal++;
        chains[chainName] = {
          root: result.rootName, joint: result.jointName, end: result.end,
          status: result.status, residualPx: Number(residual.toFixed(6)),
          targetDistancePx: Number(result.targetDistance.toFixed(6)),
          minReachPx: Number(result.minReach.toFixed(6)),
          maxReachPx: Number(result.maxReach.toFixed(6)),
        };
      }
      for (const [name, childName] of Object.entries(IK_SEGMENT_CHILD)) {
        const rest = rig.lastRestSegmentLengths[name];
        const a = rig.bones.get(name).getWorldPosition(new THREE.Vector3());
        const b = rig.bones.get(childName).getWorldPosition(new THREE.Vector3());
        const actual = a.distanceTo(b);
        const error = rest > 0 ? Math.abs(actual / rest - 1) * 100 : 0;
        rests[name] = Number(rest.toFixed(6));
        segments[name] = Number(error.toFixed(6));
        segmentMax = Math.max(segmentMax, error); segmentSum += error; segmentCount++;
      }
      residualByArmature[rig.label] = residuals;
      segmentByArmature[rig.label] = segments;
      restByArmature[rig.label] = rests;
      chainsByArmature[rig.label] = chains;
      reachByArmature[rig.label] = {reachable: rigReachable, total: rigTotal,
        rate: rigTotal ? rigReachable / rigTotal : 0};
    }
    this.lastIkResidualPx = {byArmature: residualByArmature,
      max: Number(residualMax.toFixed(6)),
      mean: residualCount ? Number((residualSum / residualCount).toFixed(6)) : 0,
      maxPx: Number(residualMax.toFixed(6)),
      meanPx: residualCount ? Number((residualSum / residualCount).toFixed(6)) : 0};
    this.lastSegmentLengthErrorPct = {byArmature: segmentByArmature,
      max: Number(segmentMax.toFixed(6)),
      mean: segmentCount ? Number((segmentSum / segmentCount).toFixed(6)) : 0};
    this.lastRestSegmentLengthPx = {byArmature: restByArmature};
    this.lastIkChains = chainsByArmature;
    this.lastContactReachability = {reachable, total,
      rate: total ? Number((reachable / total).toFixed(6)) : 0,
      byArmature: reachByArmature, residualTolerancePx: 1,
      basis: "valid contact-bearing P wrist/ankle targets; no inferred contacts or hidden hold snapping"};
  }

  measureJointErrors(jointTargets) {
    const byArmature = {};
    let maxPx = 0, sum = 0, count = 0;
    const world = new THREE.Vector3();
    for (const rig of this.rigs) {
      const errors = {};
      for (const [name, target] of Object.entries(jointTargets)) {
        const bone = rig.bones.get(name);
        if (!bone) continue;
        bone.getWorldPosition(world);
        const error = world.distanceTo(target);
        errors[name] = Number(error.toFixed(6));
        maxPx = Math.max(maxPx, error); sum += error; count++;
      }
      byArmature[rig.label] = errors;
    }
    return {byArmature, maxPx: Number(maxPx.toFixed(6)),
      meanPx: count ? Number((sum / count).toFixed(6)) : 0};
  }

  setVisible(visible) {
    this.group.visible = !!visible;
  }

  diagnostics() {
    const body = this.rigs[0];
    const quaternionEvidence = {};
    for (const name of ["pelvis", "neck_01", "upperarm_l", "lowerarm_r", "thigh_l", "calf_r", "foot_r"]) {
      const bone = body.bones.get(name);
      quaternionEvidence[name] = bone.quaternion.toArray().map(value => Number(value.toFixed(6)));
    }
    const orientationRoot = this.cleanSingleRig ? body.root.getObjectByName("ClimberBackRoot") : this.group;
    const frontWorld = new THREE.Vector3(0, 0, 1).applyQuaternion(
      (orientationRoot || this.group).getWorldQuaternion(new THREE.Quaternion()));
    return {
      ready: true, assets: this.assets.map(asset => asset.role), armatures: this.rigs.length,
      bodyBones: body.bones.size, retargetedBoneUpdates: this.lastApplied,
      positionBindings: this.lastPositionBindings, jointErrorsPx: this.lastJointErrorsPx,
      ikResidualPx: this.lastIkResidualPx,
      segmentLengthErrorPct: this.lastSegmentLengthErrorPct,
      restSegmentLengthPx: this.lastRestSegmentLengthPx,
      ikChains: this.lastIkChains,
      contactReachability: this.lastContactReachability,
      depthModel: this.lastDepthModel,
      grip: this.lastGrip,
      ankleOrientation: "neutral_rest_relative_to_calf",
      backFacing: frontWorld.z < -0.999, yawRadians: this.group.rotation.y,
      frontAxisWorld: frontWorld.toArray().map(value => Number(value.toFixed(6))),
      appearance: this.appearance,
      maleMorphMeshes: this.maleMorphMeshes, unit: this.scaleInfo.unit,
      torsoUnit: this.scaleInfo.torsoUnit, limbUnit: this.scaleInfo.limbUnit,
      unitMethod: this.scaleInfo.unitMethod,
      medianTorso: this.scaleInfo.medianTorso, restTorsoMetres: this.scaleInfo.restTorso,
      lastTime: this.lastTime, quaternions: quaternionEvidence,
      method: "COCO17 P + fixed-rest-length hierarchical two-bone cosine IK; neutral calf-relative ankles; not 3D motion capture",
    };
  }
}

export async function createClimbingGLBRuntime({scene, config, GLTFLoader, frames}) {
  if (!config || !config.character) throw new Error("scene_runtime.js 缺少 character 配置");
  const sceneURL = config.sceneUrl || "scene.json";
  const [sceneData, jointData] = await Promise.all([
    fetchJSON(sceneURL, "scene.json"), fetchJSON(config.character.joints, "MakeHuman joints"),
  ]);
  const joints = jointData && jointData.bones;
  if (!joints || typeof joints !== "object") throw new Error("base_body.joints.json 缺少 bones 对象");
  const cleanSingleRig = !!config.character.cleanSingleRig;
  const specs = cleanSingleRig ? [{role: "clean", url: config.character.body}] : [
    {role: "body", url: config.character.body},
    ...(config.character.attachments || []).map(item => ({role: item.role, url: item.url})),
  ];
  if ((!cleanSingleRig && specs.length !== 5) || specs.some(item => !item.url)) {
    throw new Error("GLB 资产配置不完整：需要 cleanSingleRig 或 base body + hair + tshirt + shorts + shoes");
  }
  const loader = new GLTFLoader();
  const assets = await Promise.all(specs.map(async item => ({...item, gltf: await loadGLB(loader, item.url, item.role)})));
  const scaleInfo = computeDisplayUnit(frames, joints);
  return new ClimbingGLBRuntime({scene, config, sceneData, joints, assets, scaleInfo});
}
