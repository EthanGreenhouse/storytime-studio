// @ts-nocheck  (node:test + .ts import specifiers are outside the renderer tsconfig; this file only runs under `node --test`)
// Run: node --test src/storytime/motion.test.ts   (Node >= 22 strips the types)
import test from "node:test";
import assert from "node:assert/strict";
import { ARCS, FACE, HEADER_BOTTOM, arcPoint, blahBox, cameraMove, fillPattern, inFace, sequenceFrame } from "./motion.ts";

test("sequence frame k shows from k/fps, held, clamped", () => {
  assert.equal(sequenceFrame(0, 15, 10), 0);
  assert.equal(sequenceFrame(1 / 30, 15, 10), 0); // 30 fps frame 1 still shows sequence frame 0
  assert.equal(sequenceFrame(2 / 30, 15, 10), 1);
  assert.equal(sequenceFrame(3 / 15, 15, 10), 3);
  assert.equal(sequenceFrame(99, 15, 10), 9);
});

test("printf pattern", () => {
  assert.equal(fillPattern("http://x/scenes/f_%04d.png", 7), "http://x/scenes/f_0007.png");
});

test("camera moves are eased and small", () => {
  assert.deepEqual(cameraMove("none", 0.5), { scale: 1, tx: 0, ty: 0 });
  assert.equal(cameraMove("push_in", 0).scale, 1);
  assert.ok(Math.abs(cameraMove("push_in", 1).scale - 1.07) < 1e-9);
  assert.ok(cameraMove("push_in", 0.1).scale < 1.07 * 0.1 + 1); // eased start is slower than linear
  assert.ok(cameraMove("pan_left", 1).tx < cameraMove("pan_left", 0).tx);
  assert.ok(cameraMove("pan_right", 1).tx > cameraMove("pan_right", 0).tx);
});

test("emote sprites never touch the face zone and are big enough (closeup + medium anchors)", () => {
  // [x, y, r] as fractions (r of the frame width): closeup heads (huge), a medium head, a small off-centre head
  for (const [, y, r] of [[0.5, 0.38, 0.3636], [0.5, 0.42, 0.4225], [0.5, 0.33, 0.15], [0.25, 0.3, 0.177]]) {
    const R = r * 1080;
    for (const [kind, arcs] of Object.entries(ARCS)) {
      for (const arc of arcs) {
        // sprite height (2 * half, in R) must be >= 0.22 R, and >= 90 px on closeups
        assert.ok(2 * arc.half * R >= Math.max(0.22 * R, R > 260 ? 90 : 0), `${kind} sprite too small`);
        for (let k = 0; k <= 20; k++) {
          const [px, py] = arcPoint(arc, k / 20);
          for (const [sx, sy] of [[0, 0], [1, 0], [-1, 0], [0, 1], [0, -1], [0.7, 0.7], [-0.7, 0.7], [0.7, -0.7], [-0.7, -0.7]]) {
            assert.ok(!inFace(px + sx * arc.half, py + sy * arc.half), `${kind} touches the face at p=${k / 20} (r=${r})`);
          }
        }
      }
    }
    // blah bubbles: about half a head wide (min 200 px), above the face, below the header
    for (const left of [true, false]) {
      const b = blahBox(0.5 * 1080, y * 1920, R, left);
      assert.ok(b.w >= 200 && b.w >= 0.9 * R * 0.95 - 1e-9, "blah bubble size");
      assert.ok(b.y - b.h / 2 >= HEADER_BOTTOM, "blah below the header");
      assert.ok((b.y + b.h * 0.95 - y * 1920) / R < FACE.dy - FACE.ry + 0.02, "blah (with tail) stays above the face top");
    }
  }
});
