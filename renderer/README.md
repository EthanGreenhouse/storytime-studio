# svp renderer (Remotion): storytime episodes

Renders a storytime `story_spec.json` (built by `svp.storytime.assemble.timeline.build_spec`) into a 1080x1920 30 fps
H.264/AAC MP4 (`StoryShort`) plus a JPEG thumbnail (`StoryThumb`). The renderer draws exactly what the spec says; it
makes no editorial decisions. Studio mode (PLAN D56): the clip compositions were removed; see `contracts/STUDIO.md`.

## Setup

```
cd renderer
npm ci
npx tsc --noEmit          # typecheck
```

The first render downloads Remotion's Chrome Headless Shell (cached in `.remotion/`, gitignored).
Fonts (Inter, Montserrat, Bebas Neue; all SIL OFL) are bundled via `@fontsource/*`: no network needed to render.

## Render

```
node src/storytime/render.mjs --spec <abs story_spec.json> --out <abs final.mp4> --thumb <abs thumb.jpg> [--concurrency N] [--crf N] [--lufs -14] [--tp -1.5]
```

`svp` calls it from the `render` stage (`svp/storytime/assemble/render.py`) under the GPU lock. `audiopost.mjs`
normalises loudness after the render.

## How media is loaded

Specs contain absolute Windows paths. `render.mjs` starts a tiny read-only HTTP server on `127.0.0.1:<random port>`
(Range requests + CORS), rewrites each referenced path to a local URL and passes the rewritten spec as `inputProps`.
Nothing is copied. `static:<name>` paths map to Remotion's `public/` dir (`npm run studio`).

## License note (Remotion)

Remotion is source-available, not MIT. As of Remotion 4.0.549 (checked at https://www.remotion.dev/docs/license/pricing.md):
free for individuals and companies of up to 3 people (all features, commercial use allowed); larger companies need a Company
license. Versions are pinned (exact) in `package.json`; review the license terms before upgrading to a major version.
