import { staticFile } from "remotion";

/**
 * Turn a spec path into something the browser/compositor can load.
 *
 * - `storytime/render.mjs` rewrites every absolute path to an `http://127.0.0.1:<port>/...` URL served by a
 *   tiny local file server (no copying of large media), so http(s) URLs pass through untouched.
 * - `static:<name>` maps to Remotion's public dir (handy in `remotion studio`).
 */
export function resolveAsset(p: string): string {
  if (p.startsWith("static:")) return staticFile(p.slice("static:".length));
  return p;
}
