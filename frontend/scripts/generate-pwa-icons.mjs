// PWA icons (M11): rasterize public/logo.svg into the PNG icons referenced by the
// web app manifest (vite.config.ts) and by the Apple meta tags (index.html).
//
//   icon-192.png / icon-512.png          purpose "any"     (installability criteria)
//   icon-maskable-512.png                purpose "maskable" (Android adaptive icon:
//                                        the logo is scaled to 80% so it stays inside
//                                        the maskable safe zone on a full-bleed bg)
//   apple-touch-icon.png (180x180)       iOS home screen (no transparency allowed)
//
// The PNGs are committed under public/icons/ AND regenerated on every dev/build
// (predev/prebuild hooks, like copy-alphatab-assets.mjs) so they can never go
// stale when logo.svg changes. Requires the `sharp` devDependency.
import { mkdirSync, readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

import sharp from "sharp";

const here = dirname(fileURLToPath(import.meta.url));
const publicDir = join(here, "..", "public");
const iconsDir = join(publicDir, "icons");
mkdirSync(iconsDir, { recursive: true });

const svg = readFileSync(join(publicDir, "logo.svg"));

// Render the SVG at 1000x1000 (its viewBox) — the base for every icon.
const base1000 = await sharp(svg).resize(1000, 1000).png().toBuffer();

await sharp(base1000).resize(192, 192).png().toFile(join(iconsDir, "icon-192.png"));
await sharp(base1000).resize(512, 512).png().toFile(join(iconsDir, "icon-512.png"));
await sharp(base1000).resize(180, 180).png().toFile(join(iconsDir, "apple-touch-icon.png"));

// Maskable: logo at 80% centered on the full-bleed black background (the SVG
// already paints a black 1000x1000 rect), so any OS mask keeps the whole lemon.
const maskable = await sharp({
  create: { width: 1000, height: 1000, channels: 3, background: "#000000" },
})
  .composite([{ input: await sharp(svg).resize(800, 800).png().toBuffer(), gravity: "center" }])
  .png()
  .toBuffer();
await sharp(maskable).resize(512, 512).png().toFile(join(iconsDir, "icon-maskable-512.png"));

console.log("PWA icons generated in public/icons/ (192, 512, maskable-512, apple-touch-180)");
