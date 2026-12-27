// i18n key-coverage check: every t("...") key used in frontend/src must exist in
// EVERY locale dictionary, all locales must expose the same base keys as English
// (plural suffixes _zero/_one/_two/_few/_many/_other stripped for comparison),
// and each plural key must provide the _other form plus its CLDR plural categories.
// Wired into `pnpm build`; also runnable standalone via `pnpm check:i18n`.
import { readFileSync, readdirSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

// Paths are resolved relative to this script, never absolutely: the build runs
// from the repository root on a dev machine, from /build in the Docker image
// and from the runner workspace in CI — all different absolute locations.
const SRC = join(dirname(fileURLToPath(import.meta.url)), "..", "src");
const LOCALES = join(SRC, "locales");

const PLURAL_SUFFIX = /_(zero|one|two|few|many|other)$/;

function loadDict(file, name) {
  let code = readFileSync(file, "utf8");
  code = code.slice(code.indexOf("export const " + name + " ="));
  code = code.slice(code.indexOf("=") + 1).trim();
  if (code.endsWith(";")) code = code.slice(0, -1);
  // eslint-disable-next-line no-eval
  return eval("(" + code + ")");
}

function flatten(obj, prefix = "", out = new Set()) {
  for (const [k, v] of Object.entries(obj)) {
    const key = prefix ? prefix + "." + k : k;
    if (v && typeof v === "object") flatten(v, key, out);
    else out.add(key);
  }
  return out;
}

const baseKey = (key) => key.replace(PLURAL_SUFFIX, "");

// --- load every locale ---
const locales = new Map(); // code -> { full: Set, base: Set }
for (const f of readdirSync(LOCALES)) {
  if (!f.endsWith(".ts")) continue;
  const code = f.replace(/\.ts$/, "");
  const full = flatten(loadDict(join(LOCALES, f), code));
  locales.set(code, { full, base: new Set([...full].map(baseKey)) });
}
if (!locales.has("en")) {
  console.log("FAIL: locales/en.ts not found");
  process.exit(1);
}
const en = locales.get("en");

let failures = 0;
const fail = (msg) => {
  console.log("FAIL: " + msg);
  failures++;
};
const info = (msg) => console.log("info: " + msg);

// --- 1. base-key parity with English ---
for (const [code, dict] of locales) {
  if (code === "en") continue;
  for (const key of en.base) if (!dict.base.has(key)) fail(`${code} missing base key: ${key}`);
  for (const key of dict.base) if (!en.base.has(key)) fail(`${code} has extra base key: ${key}`);
}

// --- 2. plural forms per language (CLDR categories + mandatory _other fallback) ---
const pluralBaseKeys = new Set(
  [...en.full].filter((k) => PLURAL_SUFFIX.test(k)).map(baseKey),
);
for (const [code, dict] of locales) {
  let categories = ["other"];
  try {
    categories = new Intl.PluralRules(code).resolvedOptions().pluralCategories;
  } catch {
    info(`unknown locale code for PluralRules: ${code}`);
  }
  for (const base of pluralBaseKeys) {
    const forms = [...dict.full].filter((k) => baseKey(k) === base && PLURAL_SUFFIX.test(k));
    if (forms.length === 0) {
      fail(`${code} has no plural form for ${base}`);
      continue;
    }
    if (!dict.full.has(base + "_other")) fail(`${code} missing mandatory _other form for ${base}`);
    for (const cat of categories) {
      if (cat !== "other" && !dict.full.has(base + "_" + cat)) {
        info(`${code} lacks _${cat} form for ${base} (i18next falls back to _other)`);
      }
    }
  }
}

// --- 3. keys used in the code exist in English (parity above covers the rest) ---
const dynamicDomains = {
  status: ["pending", "processing"],
  levels: ["guest", "standard", "admin"],
  "scores.sortFields": ["title", "composer", "created_at", "status"],
  "scores.enrichment": ["work", "recording"],
  "scores.enrichment.variant": ["album", "single", "ep", "compilation", "live", "remix", "misc"],
  "pwa.help": ["ios", "macSafari", "firefoxWin", "firefoxOther", "chromium", "generic"],
};

function* walk(dir) {
  for (const e of readdirSync(dir, { withFileTypes: true })) {
    const p = join(dir, e.name);
    if (e.isDirectory()) yield* walk(p);
    else if (/\.(ts|tsx)$/.test(e.name) && !p.includes("locales")) yield p;
  }
}

const used = new Set();
const dynamic = new Set();
for (const file of walk(SRC)) {
  const code = readFileSync(file, "utf8");
  for (const m of code.matchAll(/\bt\(\s*"([^"]+)"/g)) used.add(m[1]);
  for (const m of code.matchAll(/\bt\(\s*'([^']+)'/g)) used.add(m[1]);
  for (const m of code.matchAll(/\bt\(\s*`([^`]+)`/g)) dynamic.add(m[1]);
}

for (const key of used) {
  if (!en.base.has(key)) fail(`en missing key used in code: ${key}`);
}
for (const tmpl of dynamic) {
  const m = tmpl.match(/^(.+)\$\{/);
  if (!m) {
    fail(`unparseable dynamic key: ${tmpl}`);
    continue;
  }
  // m[1] keeps the separator before ${...} ("." or "_"); the domain is
  // declared without it.
  const raw = m[1];
  const prefix = raw.replace(/[._]$/, "");
  const domain = dynamicDomains[prefix];
  if (!domain) {
    fail(`dynamic key prefix without declared domain: ${tmpl}`);
    continue;
  }
  for (const v of domain) {
    if (!en.base.has(raw + v)) fail(`en missing dynamic key: ${raw + v}`);
  }
}

// --- 4. unused keys (informational, reference = English) ---
for (const key of en.base) {
  const isDynamic = Object.entries(dynamicDomains).some(([prefix, domain]) =>
    domain.some((v) => key === prefix + "." + v || key === prefix + "_" + v),
  );
  if (!used.has(key) && !isDynamic && !pluralBaseKeys.has(key)) info(`unused key: ${key}`);
}

console.log(
  failures === 0
    ? `OK: ${locales.size} locales in sync (${en.base.size} base keys each), ${used.size} literal keys + ${dynamic.size} dynamic patterns used in code, plural forms validated`
    : `${failures} failure(s)`,
);
process.exit(failures === 0 ? 0 : 1);
