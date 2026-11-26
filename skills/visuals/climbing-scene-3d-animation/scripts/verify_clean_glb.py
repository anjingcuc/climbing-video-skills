from __future__ import annotations
import argparse
import json
from pathlib import Path
from playwright.sync_api import sync_playwright


def main():
    ap = argparse.ArgumentParser(description="Verify a Blender-clean single-rig climbing GLB in a live browser")
    ap.add_argument("--url", default="http://127.0.0.1:8769")
    ap.add_argument("--out", required=True, type=Path)
    ap.add_argument("--scan-step", type=int, default=2, help="penetration scan: frames per step (1 = every frame)")
    ap.add_argument("--penetration-report-only", action="store_true",
                    help="measure interpenetration without failing on it (first run on a new clip)")
    a = ap.parse_args()
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page(viewport={"width": 1080, "height": 1920})
        errors = []
        page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(a.url, wait_until="domcontentloaded", timeout=90000)
        page.wait_for_function("window.__CLIMBING_PREBUILT_GLB__ === true || window.__CLIMBING_GLB_ERROR__", timeout=60000)
        # photo wall and GLB both load asynchronously; wait for them before sampling
        page.wait_for_function("(window.__CLIMBING_SCENE_PHOTO__ && !window.__CLIMBING_SCENE_PHOTO__.requested) || (window.__CLIMBING_SCENE_PHOTO__ && (window.__CLIMBING_SCENE_PHOTO__.loaded || window.__CLIMBING_SCENE_PHOTO__.error))", timeout=60000)
        result = page.evaluate("""() => {
          // sample times follow the clip length (fractions), then repeat two for the seek test
          const dur = Number(window.__ANIM_DATA.timings.dur) || 30;
          const times = [0.12, 0.28, 0.45, 0.62, 0.80, 0.95, 0.62, 0.12].map(f => Math.round(f * dur * 100) / 100);
          const holdCount = window.__ANIM_DATA.holds.length;
          const photo = window.__CLIMBING_SCENE_PHOTO__ || {requested: false};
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
              return {time, sample, armatures: rt.rigs.length, bones: rt.rigs.map(r => r.bones.size),
              groupVisible: rt.group.visible, cleanSingleRig: rt.cleanSingleRig,
              sceneGeometry: window.__CLIMBING_SCENE_GEOMETRY__,
              sceneAssets: window.__CLIMBING_SCENE_ASSETS__,
              scenePhoto: window.__CLIMBING_SCENE_PHOTO__,
              appearance: rt.appearance, morphMeshes, extrudeMeshes};
          });
          const byKey = {};
          for (const item of samples) {
            const key = String(item.time), q = item.sample.glb && item.sample.glb.quaternions;
            if (q) (byKey[key] || (byKey[key] = [])).push(JSON.stringify(q));
          }
          const deterministicSeek = Object.values(byKey).every(values => values.every(v => v === values[0]));
          // every hold keeps its GRIP outline, or the clip says so explicitly (never silently)
          const contoursOk = samples.every(item => item.sample.contours.fallbackIds.length === 0
            && item.sample.contours.withContour === item.sample.contours.total
            && item.sample.contours.total === holdCount);
          const photoOk = !photo.requested || photo.loaded === true;
          const ok = !window.__CLIMBING_GLB_ERROR__ && contoursOk && photoOk && samples.every(item =>
            item.sample.prebuiltGLB === true && item.sample.proceduralVisible === false &&
            item.groupVisible && item.cleanSingleRig && item.armatures === 1 &&
            item.bones.every(count => count === 53) && item.sample.glb.retargetedBoneUpdates === 16 &&
            item.sample.glb.positionBindings === 4 && item.sample.glb.backFacing === true &&
            item.sample.glb.segmentLengthErrorPct.max < 0.01 &&
            item.sample.glb.ankleOrientation === 'neutral_rest_relative_to_calf' &&
            item.extrudeMeshes >= holdCount && item.morphMeshes === 0 &&
            item.sceneGeometry && item.sceneGeometry.wallFrontZ === 0 &&
            item.sceneAssets && !item.sceneAssets.error &&
            item.sample.glb.depthModel && item.sample.glb.grip &&
            item.appearance.source === 'blender_prepare_climber.py') && deterministicSeek;
          return {ok, deterministicSeek, contoursOk, photoOk, holdCount, samples, error: window.__CLIMBING_GLB_ERROR__,
            photo, dynamics: window.__CLIMBING_DYNAMICS__};
        }""")
        # joint-level interpenetration scan over the whole clip (metres; hand-hand,
        # hand-head, elbow/knee-torso, wall clearance). Report-only lets an
        # operator measure a new clip before the gate is enforced.
        result["penetration"] = page.evaluate(
            "() => window.__ANIM3D_SCAN ? window.__ANIM3D_SCAN(%d) : null" % a.scan_step)
        penetration = result["penetration"]
        if penetration is not None:
            for pair in (penetration.get("pairs") or {}).values():
                pair["m"] = round(pair["m"], 4)
            for item in penetration.get("violations") or []:
                item["m"] = round(item["m"], 4)
            if penetration.get("wallM") is not None:
                penetration["wallM"] = round(penetration["wallM"], 4)
        result["consoleErrors"] = errors
        penetration_ok = penetration is None or a.penetration_report_only or bool(penetration.get("ok"))
        result["ok"] = bool(result["ok"] and not errors and penetration_ok)
        browser.close()
    a.out.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    summary = {"ok": result["ok"], "deterministicSeek": result["deterministicSeek"],
               "consoleErrors": errors}
    if penetration is not None:
        summary["penetration"] = {"ok": bool(penetration.get("ok")), "wallM": penetration.get("wallM"),
                                  "violations": penetration.get("violations")}
        if a.penetration_report_only:
            summary["penetration"]["gate"] = "report-only"
    print(json.dumps(summary, ensure_ascii=False))
    if not result["ok"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
