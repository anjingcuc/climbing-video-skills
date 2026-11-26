# -*- coding: utf-8 -*-
"""Fixed-length two-bone IK regression tests for the real GLB runtime.

The browser-free harness executes the actual MakeHumanRig implementation with
Three.js and the metric MakeHuman joint sidecar.  It intentionally fails on the
legacy per-joint worldToLocal stretching implementation.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import subprocess

import pytest


ROOT = Path(__file__).resolve().parents[1]
RUNTIME = ROOT / "scripts" / "glb_runtime.js"
THREE = Path(os.environ.get(
    "CLIMBING_THREE_R160", r"D:\workspace\climbing-videos\assets\three-r160"
)) / "three.module.js"
JOINTS = Path(os.environ.get(
    "CLIMBING_CHARACTER_ASSETS", r"D:\workspace\climbing-videos\assets\charactercreator-cc0"
)) / "base_body.joints.json"
UNIT = 94.71030272436647


def _run_harness(tmp_path: Path, mode: str) -> dict:
    if not THREE.is_file() or not JOINTS.is_file():
        pytest.skip("local Three.js r160 / MakeHuman sidecar fixture is unavailable")
    if not shutil.which("node"):
        pytest.skip("Node.js is unavailable")
    runtime = tmp_path / "glb_runtime_under_test.mjs"
    source = RUNTIME.read_text(encoding="utf-8")
    source = source.replace(
        'import * as THREE from "three";',
        f'import * as THREE from {json.dumps(THREE.as_uri())};', 1,
    )
    runtime.write_text(source, encoding="utf-8")
    joints = json.loads(JOINTS.read_text(encoding="utf-8"))["bones"]
    script = tmp_path / "harness.mjs"
    script.write_text(f"""
import * as THREE from {json.dumps(THREE.as_uri())};
const runtime = await import({json.dumps(runtime.as_uri())});
const joints = {json.dumps(joints)};
const UNIT = {UNIT};
const mode = {json.dumps(mode)};
const output = value => console.log(JSON.stringify(value));
const near = (a, b, eps = 1e-6) => Math.abs(a - b) <= eps;

if (mode === "math") {{
  if (typeof runtime.solveTwoBoneIK !== "function") {{
    output({{exported: false}}); process.exit(0);
  }}
  const V = (x, y, z = 0) => new THREE.Vector3(x, y, z);
  const reachable = runtime.solveTwoBoneIK(V(0, 0), V(30, 0), 20, 20, V(10, 10));
  const opposite = runtime.solveTwoBoneIK(V(0, 0), V(30, 0), 20, 20, V(10, -10));
  const far = runtime.solveTwoBoneIK(V(0, 0), V(50, 0), 20, 20, V(10, 10));
  const nearResult = runtime.solveTwoBoneIK(V(0, 0), V(2, 0), 20, 10, V(1, 1));
  const coincident = runtime.solveTwoBoneIK(V(0, 0), V(0, 0), 20, 20, V(0, 1));
  const lengths = result => [
    result.root.distanceTo(result.joint), result.joint.distanceTo(result.endEffector)
  ];
  output({{exported: true,
    reachable: {{status: reachable.status, residual: reachable.residual,
      lengths: lengths(reachable), joint: reachable.joint.toArray(),
      end: reachable.endEffector.toArray()}},
    oppositeJoint: opposite.joint.toArray(),
    far: {{status: far.status, residual: far.residual, lengths: lengths(far)}},
    near: {{status: nearResult.status, residual: nearResult.residual, lengths: lengths(nearResult)}},
    coincident: {{status: coincident.status, residual: coincident.residual,
      lengths: lengths(coincident), finite: coincident.joint.toArray().every(Number.isFinite)}},
  }});
  process.exit(0);
}}

if (mode === "scale") {{
  const k = Array.from({{length: 17}}, () => [0, 0, 1]);
  k[5] = k[6] = [0, 50, 1]; k[11] = k[12] = [0, 0, 1];
  k[7] = k[8] = [0, 0, 1]; k[9] = k[10] = [0, -50, 1];
  k[13] = k[14] = [0, -50, 1]; k[15] = k[16] = [0, -100, 1];
  const scale = runtime.computeDisplayUnit([{{i: 0, k}}], joints);
  output({{scale}});
  process.exit(0);
}}

if (mode === "depth") {{
  const points = Array.from({{length: 17}}, (_, i) => new THREE.Vector3(i * 10, i * 5, 0));
  const valid = Array(17).fill(true);
  const posture = runtime.computeDepthPosture(points, valid, [
    {{limb: "rh", hold: {{id: 1}}, x: 999, y: 999, z: 20}},
    {{limb: "lf", hold: {{id: 2}}, x: 999, y: 999, z: 12}},
  ]);
  const targets = runtime.makeJointTargets(points, valid, 24, posture.depths, posture.contactTargets);
  output({{hand: targets.hand_r.toArray(), foot: targets.foot_l.toArray(),
    expectedHand: points[10].toArray(), expectedFoot: points[15].toArray(),
    method: posture.method}});
  process.exit(0);
}}

function buildSyntheticRig() {{
  const asset = new THREE.Group();
  const parents = {{
    Root: null, pelvis: "Root", spine_01: "pelvis", spine_02: "spine_01",
    spine_03: "spine_02", neck_01: "spine_03", head: "neck_01",
    clavicle_l: "spine_03", upperarm_l: "clavicle_l", lowerarm_l: "upperarm_l",
    hand_l: "lowerarm_l", middle_01_l: "hand_l",
    clavicle_r: "spine_03", upperarm_r: "clavicle_r", lowerarm_r: "upperarm_r",
    hand_r: "lowerarm_r", middle_01_r: "hand_r",
    thigh_l: "pelvis", calf_l: "thigh_l", foot_l: "calf_l", ball_l: "foot_l",
    thigh_r: "pelvis", calf_r: "thigh_r", foot_r: "calf_r", ball_r: "foot_r",
  }};
  const bones = {{}};
  for (const [name, parent] of Object.entries(parents)) {{
    const bone = new THREE.Bone(); bone.name = name; bones[name] = bone;
    const p = joints[name], pp = parent ? joints[parent] : [0, 0, 0];
    bone.position.set(p[0] - pp[0], p[1] - pp[1], p[2] - pp[2]);
    (parent ? bones[parent] : asset).add(bone);
  }}
  asset.updateMatrixWorld(true);
  const rig = new runtime.MakeHumanRig(asset, joints, "synthetic");
  const carrier = new THREE.Group(); carrier.scale.setScalar(UNIT); carrier.add(asset);
  carrier.updateMatrixWorld(true);
  return {{rig, carrier}};
}}

function pose(variant = 0) {{
  const xy = [[0, 135], [0, 130], [0, 130], [0, 130], [0, 130],
    [-20, 100], [20, 100], [-38, 112 + variant], [38, 112 + variant],
    [-55, 100], [55, 100], [-10, 50], [10, 50], [-12, 10], [12, 10],
    [-12, -30], [12, -30]];
  return xy.map(([x, y]) => new THREE.Vector3(x, y, 0));
}}
function snapshot(rig) {{
  return [...rig.bones].map(([name, bone]) => [name,
    ...bone.position.toArray(), ...bone.quaternion.toArray()]);
}}
function distance(a, b) {{
  return Math.hypot(...a.map((value, i) => value - b[i]));
}}

const {{rig, carrier}} = buildSyntheticRig();
const points = pose(), valid = Array(17).fill(true);
const targets = runtime.makeJointTargets(points, valid, 24);
const directions = runtime.makeTargetDirections(points, valid);
rig.applyDirections(directions, targets); carrier.updateMatrixWorld(true);
const first = snapshot(rig);
rig.applyDirections(runtime.makeTargetDirections(pose(7), valid),
  runtime.makeJointTargets(pose(7), valid, 24));
rig.applyDirections(directions, targets); carrier.updateMatrixWorld(true);
const second = snapshot(rig);
let seekDelta = 0;
for (let i = 0; i < first.length; i++) {{
  for (let j = 1; j < first[i].length; j++) {{
    seekDelta = Math.max(seekDelta, Math.abs(first[i][j] - second[i][j]));
  }}
}}
const segments = [];
for (const [rootName, childName] of [
  ["upperarm_l", "lowerarm_l"], ["lowerarm_l", "hand_l"],
  ["upperarm_r", "lowerarm_r"], ["lowerarm_r", "hand_r"],
  ["thigh_l", "calf_l"], ["calf_l", "foot_l"],
  ["thigh_r", "calf_r"], ["calf_r", "foot_r"],
]) {{
  const a = rig.bones.get(rootName).getWorldPosition(new THREE.Vector3());
  const b = rig.bones.get(childName).getWorldPosition(new THREE.Vector3());
  const actual = a.distanceTo(b), rest = distance(joints[rootName], joints[childName]) * UNIT;
  segments.push({{name: rootName, actual, rest, errorPct: Math.abs(actual / rest - 1) * 100}});
}}
const restFoot = rig.restLocal.get(rig.bones.get("foot_l")).quaternion;
output({{
  maxSegmentLengthErrorPct: Math.max(...segments.map(item => item.errorPct)), segments,
  ankleLocalAngleFromRest: rig.bones.get("foot_l").quaternion.angleTo(restFoot),
  shoulderResidual: rig.bones.get("upperarm_l").getWorldPosition(new THREE.Vector3())
    .distanceTo(targets.upperarm_l),
  wristResidual: rig.bones.get("hand_l").getWorldPosition(new THREE.Vector3())
    .distanceTo(targets.hand_l),
  seekDelta,
}});
""", encoding="utf-8")
    completed = subprocess.run(
        ["node", str(script)], text=True, capture_output=True, timeout=30, check=False,
    )
    if completed.returncode:
        pytest.fail(f"Node harness failed ({completed.returncode}):\n{completed.stdout}\n{completed.stderr}")
    return json.loads(completed.stdout)


def test_real_rig_preserves_segment_lengths_and_neutral_ankle(tmp_path):
    result = _run_harness(tmp_path, "rig")
    assert result["maxSegmentLengthErrorPct"] <= 5.0, result["segments"]
    assert result["shoulderResidual"] < 1e-4
    assert result["wristResidual"] < 1e-4  # this reachable target must not be sacrificed
    assert result["ankleLocalAngleFromRest"] < 1e-6
    assert result["seekDelta"] < 1e-6


def test_two_bone_cosine_ik_reachable_unreachable_and_bend_side(tmp_path):
    result = _run_harness(tmp_path, "math")
    assert result["exported"], "runtime.solveTwoBoneIK export is missing"
    reachable = result["reachable"]
    assert reachable["status"] == "reachable"
    assert reachable["residual"] < 1e-6
    assert all(abs(length - 20) < 1e-6 for length in reachable["lengths"])
    assert reachable["joint"][1] > 0 and result["oppositeJoint"][1] < 0

    far = result["far"]
    assert far["status"] == "too_far" and abs(far["residual"] - 10) < 1e-6
    assert all(abs(length - 20) < 1e-6 for length in far["lengths"])

    near = result["near"]
    assert near["status"] == "too_close" and abs(near["residual"] - 8) < 1e-6
    assert abs(near["lengths"][0] - 20) < 1e-6
    assert abs(near["lengths"][1] - 10) < 1e-6

    coincident = result["coincident"]
    assert coincident["finite"] and coincident["status"] == "reachable"
    assert coincident["residual"] < 1e-6
    assert all(abs(length - 20) < 1e-6 for length in coincident["lengths"])


def test_display_unit_uses_limb_reach_not_torso_only(tmp_path):
    scale = _run_harness(tmp_path, "scale")["scale"]
    assert scale["torsoUnit"] < 100
    assert scale["limbUnit"] > 100
    assert scale["unit"] == pytest.approx(scale["limbUnit"])
    assert scale["unitMethod"] == "max(torso_unit, p85_full_limb_ratio)"


def test_contact_surface_depth_does_not_move_wrist_or_ankle_to_hold_centre(tmp_path):
    result = _run_harness(tmp_path, "depth")
    assert result["hand"][:2] == result["expectedHand"][:2]
    assert result["foot"][:2] == result["expectedFoot"][:2]
    assert result["hand"][2] == pytest.approx(23)
    assert result["foot"][2] == pytest.approx(20)
    assert "not measured 3D depth" in result["method"]


def test_runtime_exposes_honest_ik_and_neutral_ankle_diagnostics():
    source = RUNTIME.read_text(encoding="utf-8")
    assert "function footDirection" not in source
    assert 'ankleOrientation: "neutral_rest_relative_to_calf"' in source
    assert "ikResidualPx" in source and "segmentLengthErrorPct" in source
    assert "contactReachability" in source


def verify_project(project: Path, output: Path) -> dict:
    """Live-browser verification with the new fixed-length IK expectations.

    Run explicitly, not as a unit test:
      python -c "from pathlib import Path; from test_glb_limb_ik import verify_project; verify_project(Path(r'...'), Path(r'.../verification.json'))"
    """
    from functools import partial
    from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
    import threading
    from playwright.sync_api import sync_playwright

    class QuietHandler(SimpleHTTPRequestHandler):
        def log_message(self, _format, *args):
            pass

    handler = partial(QuietHandler, directory=str(project.resolve()))
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            page = browser.new_page(viewport={"width": 1080, "height": 1920})
            errors = []
            page.on("console", lambda message: errors.append(message.text)
                    if message.type == "error" else None)
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.goto(f"http://127.0.0.1:{server.server_port}", wait_until="networkidle")
            page.wait_for_function(
                "window.__CLIMBING_PREBUILT_GLB__ === true || window.__CLIMBING_GLB_ERROR__",
                timeout=60000,
            )
            result = page.evaluate("""() => {
              const times = [2.5, 5.7, 10.8, 15.8, 28.5, 10.8, 2.5];
              const samples = times.map(time => {
                const sample = window.__ANIM3D.sample(time);
                const rt = window.__CLIMBING_GLB_RUNTIME__;
                if (!rt) return {time, sample, error: window.__CLIMBING_GLB_ERROR__};
                let morphMeshes = 0, extrudeMeshes = 0;
                for (const asset of rt.assets) asset.gltf.scene.traverse(mesh => {
                  if (mesh.morphTargetDictionary) morphMeshes++;
                });
                rt.scene.traverse(mesh => {
                  if (mesh.isMesh && mesh.geometry && mesh.geometry.type === 'ExtrudeGeometry') extrudeMeshes++;
                });
                const transformEvidence = rt.rigs.map(rig => [...rig.bones].map(([name, bone]) => [
                  name, ...bone.position.toArray(), ...bone.quaternion.toArray(), ...bone.scale.toArray()
                ]));
                return {time, sample, armatures: rt.rigs.length, bones: rt.rigs.map(r => r.bones.size),
                  groupVisible: rt.group.visible, cleanSingleRig: rt.cleanSingleRig,
                  appearance: rt.appearance, morphMeshes, extrudeMeshes, transformEvidence};
              });
              const byKey = {};
              for (const item of samples) {
                const key = String(item.time);
                (byKey[key] || (byKey[key] = [])).push(JSON.stringify(item.transformEvidence));
              }
              const deterministicSeek = Object.values(byKey).every(values =>
                values.every(value => value === values[0]));
              const ok = !window.__CLIMBING_GLB_ERROR__ && samples.every(item => {
                const glb = item.sample.glb;
                return item.sample.prebuiltGLB === true && item.sample.proceduralVisible === false &&
                  item.groupVisible && item.cleanSingleRig && item.armatures === 1 &&
                  item.bones.every(count => count === 53) && glb.retargetedBoneUpdates === 16 &&
                  glb.positionBindings === 4 && glb.backFacing === true &&
                  glb.segmentLengthErrorPct.max <= 5 &&
                  glb.ankleOrientation === 'neutral_rest_relative_to_calf' &&
                  Number.isFinite(glb.ikResidualPx.max) && glb.contactReachability.total === 4 &&
                  item.sample.contours.withContour === 3 && item.sample.contours.total === 3 &&
                  item.sample.contours.fallbackIds.length === 0 &&
                  item.extrudeMeshes >= 3 && item.morphMeshes === 0 &&
                  item.appearance.source === 'blender_prepare_climber.py';
              }) && deterministicSeek;
              return {ok, deterministicSeek, samples, error: window.__CLIMBING_GLB_ERROR__};
            }""")
            result["consoleErrors"] = errors
            result["ok"] = bool(result["ok"] and not errors)
            result["verificationContract"] = {
                "positionBindings": 4, "retargetedBoneUpdates": 16,
                "segmentLengthErrorPctMax": 5,
                "ikResidual": "reported, never forced to zero",
                "ankleOrientation": "neutral_rest_relative_to_calf",
            }
            result["summary"] = [
                {"time": item["time"],
                 "ikResidualMaxPx": item["sample"]["glb"]["ikResidualPx"]["max"],
                 "ikResidualMeanPx": item["sample"]["glb"]["ikResidualPx"]["mean"],
                 "segmentLengthErrorMaxPct": item["sample"]["glb"]["segmentLengthErrorPct"]["max"],
                 "contactReachability": item["sample"]["glb"]["contactReachability"]["rate"],
                 "jointErrorsMaxPx": item["sample"]["glb"]["jointErrorsPx"]["maxPx"]}
                for item in result["samples"][:5]
            ]
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)
    output.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"ok": result["ok"], "deterministicSeek": result["deterministicSeek"],
                      "summary": result["summary"], "consoleErrors": result["consoleErrors"]},
                     ensure_ascii=False, indent=2))
    if not result["ok"]:
        raise RuntimeError(f"fixed-length IK browser verification failed: {output}")
    return result
