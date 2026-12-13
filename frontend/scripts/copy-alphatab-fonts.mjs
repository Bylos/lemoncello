// alphaTab's bundle requests its engraving font at runtime from
// `<base>/assets/font/Bravura.woff2` (then .woff, .otf). Those files live in
// the npm package (node_modules/@coderline/alphatab/dist/font/) but Vite does
// not copy them into dist/ — in production they 404 and alphaTab cannot render
// ("[AlphaTab][Font] Loading Failed, rendering cannot start"). Copy them into
// public/ so both `vite dev` and `vite build` serve them at /assets/font/.
import { copyFileSync, mkdirSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const here = dirname(fileURLToPath(import.meta.url));
const srcDir = join(here, "..", "node_modules", "@coderline", "alphatab", "dist", "font");
const outDir = join(here, "..", "public", "assets", "font");

mkdirSync(outDir, { recursive: true });
for (const name of ["Bravura.woff2", "Bravura.woff", "Bravura.otf"]) {
  copyFileSync(join(srcDir, name), join(outDir, name));
}
