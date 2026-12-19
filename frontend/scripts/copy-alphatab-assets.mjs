// alphaTab runtime assets that Vite does not emit into dist/ by itself:
//
// 1. The engraving font: alphaTab's bundle requests it at runtime from
//    `<base>/assets/font/Bravura.woff2` (then .woff, .otf). Those files live in
//    the npm package (node_modules/@coderline/alphatab/dist/font/) but Vite does
//    not copy them into dist/ — in production they 404 and alphaTab cannot render
//    ("[AlphaTab][Font] Loading Failed, rendering cannot start").
//
// 2. alphaTab.core.mjs: the audio worklet is referenced via
//    `new URL("./alphaTab.worklet.mjs", import.meta.url)` passed to
//    `audioWorklet.addModule()`. Vite treats that as a plain asset and, with
//    `build.assetsInlineLimit` returning false for alphaTab files (see
//    vite.config.ts), emits the worklet as a real file under /assets/. The
//    worklet starts with `import "./alphaTab.core.mjs"`, which must resolve
//    next to it — hence this copy into public/ so both `vite dev` and
//    `vite build` serve it at /assets/alphaTab.core.mjs.
import { copyFileSync, mkdirSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const here = dirname(fileURLToPath(import.meta.url));
const distDir = join(here, "..", "node_modules", "@coderline", "alphatab", "dist");
const publicAssets = join(here, "..", "public", "assets");

const fontOutDir = join(publicAssets, "font");
mkdirSync(fontOutDir, { recursive: true });
for (const name of ["Bravura.woff2", "Bravura.woff", "Bravura.otf"]) {
  copyFileSync(join(distDir, "font", name), join(fontOutDir, name));
}

copyFileSync(join(distDir, "alphaTab.core.mjs"), join(publicAssets, "alphaTab.core.mjs"));
