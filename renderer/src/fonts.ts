import { continueRender, delayRender } from "remotion";
import inter600 from "@fontsource/inter/files/inter-latin-600-normal.woff2";
import inter800 from "@fontsource/inter/files/inter-latin-800-normal.woff2";
import mont600 from "@fontsource/montserrat/files/montserrat-latin-600-normal.woff2";
import mont800 from "@fontsource/montserrat/files/montserrat-latin-800-normal.woff2";
import mont900 from "@fontsource/montserrat/files/montserrat-latin-900-normal.woff2";
import bebas400 from "@fontsource/bebas-neue/files/bebas-neue-latin-400-normal.woff2";

// Fonts ship inside the bundle via @fontsource (all SIL OFL licensed): no network needed at render time.
const FACES: { family: string; weight: string; url: string }[] = [
  { family: "Inter", weight: "600", url: inter600 },
  { family: "Inter", weight: "800", url: inter800 },
  { family: "Montserrat", weight: "600", url: mont600 },
  { family: "Montserrat", weight: "800", url: mont800 },
  { family: "Montserrat", weight: "900", url: mont900 },
  { family: "Bebas Neue", weight: "400", url: bebas400 },
];

let started = false;
let resolveReady: () => void = () => {};

/** Load every font face once; rendering waits (delayRender) until all are ready. */
export function loadFonts(): void {
  if (started || typeof document === "undefined") return;
  started = true;
  fontsReady = new Promise<void>((r) => (resolveReady = r));
  const handle = delayRender("svp fonts", { timeoutInMilliseconds: 60000 });
  Promise.all(
    FACES.map(async (f) => {
      const face = new FontFace(f.family, `url(${f.url}) format("woff2")`, { weight: f.weight });
      await face.load();
      document.fonts.add(face);
    }),
  )
    .then(() => {
      resolveReady();
      continueRender(handle);
    })
    .catch((err) => {
      console.error("font load failed", err);
      resolveReady();
      continueRender(handle);
    });
}

export const KNOWN_FONTS = ["Inter", "Montserrat", "Bebas Neue"];

/** Resolves when all faces are loaded (immediately outside a browser). */
export let fontsReady: Promise<void> = Promise.resolve();
