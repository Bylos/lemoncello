import type { AlphaTabApi } from "@coderline/alphatab";

/** Printable A4 height / width (210x297mm page with 10mm margins -> 190x277mm). */
const A4_PRINTABLE_ASPECT = 277 / 190;

interface A4Partial {
  el: Element;
  top: number;
  h: number;
}

/** The alphaTab partials (one absolutely-positioned div per rendered system, each
 * holding an <svg class="at-surface-svg">) with their Y position in the surface. */
function a4Partials(container: HTMLElement): A4Partial[] {
  const surface = container.querySelector(".at-surface");
  if (!surface) return [];
  return Array.from(surface.children)
    .filter((el) => el.querySelector("svg.at-surface-svg"))
    .map((el) => {
      const html = el as HTMLElement;
      return {
        el,
        top: parseFloat(html.style.top) || html.offsetTop || 0,
        h: parseFloat(html.style.height) || html.offsetHeight || 0,
      };
    })
    .sort((a, b) => a.top - b.top);
}

/** Page capacity in surface pixels for a given page aspect (H / W): one page holds
 * `width * aspect` vertical pixels. */
function pageCapacity(container: HTMLElement, aspect: number): number {
  const svg = container.querySelector("svg.at-surface-svg");
  const w = svg
    ? parseFloat(svg.getAttribute("width") || "") || svg.getBoundingClientRect().width
    : 0;
  return w * aspect;
}

/** One rendered page of the surface: its start offset and the bottom of its content. */
export interface SurfacePage {
  start: number;
  end: number;
}

/** Split the rendered surface into pages for the given aspect (H / W), with the
 * start offset AND the real content bottom of each page. Breaks only ever happen
 * BETWEEN two partials (systems), so a staff is never split across two pages.
 * Exported for the paged notation view (full A4 aspect); printing uses the
 * printable aspect. `widthPx` overrides the surface width used for the page
 * capacity (the paged view knows its fixed layout width; the SVG's own width
 * attribute / bounding rect may not match it under a CSS scale). Unlike the print
 * clone (auto-height page divs, never clipped), the paged view clips at the page
 * height — so it needs each page's real content bottom to size the viewport and
 * never cut the last system of a page. */
export function surfacePages(
  container: HTMLElement,
  aspect: number,
  widthPx?: number,
): SurfacePage[] {
  const partials = a4Partials(container);
  if (partials.length === 0) return [];
  const capacity = widthPx ? widthPx * aspect : pageCapacity(container, aspect);
  if (!capacity) return [];
  const pages: SurfacePage[] = [{ start: partials[0].top, end: partials[0].top + partials[0].h }];
  let pageBottom = pages[0].start + capacity;
  for (const p of partials) {
    const last = pages[pages.length - 1];
    if (p.top + p.h > pageBottom && p.top > last.start) {
      pages.push({ start: p.top, end: p.top + p.h });
      pageBottom = p.top + capacity;
    } else {
      last.end = Math.max(last.end, p.top + p.h);
    }
  }
  return pages;
}

/** Y offsets at which a new page starts, for the given page aspect (H / W). */
export function surfacePageStarts(container: HTMLElement, aspect: number, widthPx?: number): number[] {
  return surfacePages(container, aspect, widthPx).map((p) => p.start);
}

/** A4 page capacity in surface pixels: at print time each svg is scaled to the
 * printable width, so one A4 page holds `width * (printable H / printable W)`. */
function a4Capacity(container: HTMLElement): number {
  return pageCapacity(container, A4_PRINTABLE_ASPECT);
}

/** Y offsets at which a new A4 page starts. */
function a4PageStarts(container: HTMLElement): number[] {
  return surfacePageStarts(container, A4_PRINTABLE_ASPECT);
}

/** Visual A4 page boundary separators in a preview container (non-destructive:
 * alphaTab's own DOM is never modified). Re-run after every alphaTab render. */
export function drawPageSeparators(container: HTMLElement): void {
  for (const sep of Array.from(container.querySelectorAll(".a4-sep"))) sep.remove();
  const starts = a4PageStarts(container);
  if (starts.length <= 1) return;
  container.style.position = "relative";
  for (const top of starts.slice(1)) {
    const sep = document.createElement("div");
    sep.className = "a4-sep";
    sep.style.top = `${top}px`;
    container.appendChild(sep);
  }
}

/** Printable A4 width in px at 96dpi (210mm page with 10mm margins -> 190mm). */
const A4_PRINTABLE_WIDTH_PX = (190 / 25.4) * 96;

/** Build the print-only rendering: a clone of the alphaTab surface where the
 * absolutely-positioned partials are stacked statically and grouped into
 * `.a4-page` divs (one per printed A4 page, cut between systems only). Every
 * partial is normalized to the printable A4 width (via a viewBox), so the
 * printed page uses the full width whatever the live canvas width was (mixer
 * open on a tablet, fullscreen, …). */
function buildPrintRoot(container: HTMLElement): HTMLElement | null {
  const partials = a4Partials(container);
  if (partials.length === 0) return null;
  const capacity = a4Capacity(container);
  if (!capacity) return null;
  const surfaceW = capacity / A4_PRINTABLE_ASPECT;
  const scale = A4_PRINTABLE_WIDTH_PX / surfaceW;
  const root = document.createElement("div");
  root.className = "at-print-root";
  // Notation reads left-to-right worldwide: the print clone stays LTR even when
  // the document is RTL (Arabic UI), like the live rendering surface.
  root.dir = "ltr";
  const inner = document.createElement("div");
  // Keep the original surface classes (e.g. "at-surface at0"): alphaTab's injected
  // stylesheet maps them to the Bravura webfont family, without which the print
  // clone would fall back to a non-music font.
  inner.className = container.querySelector(".at-surface")?.className || "at-surface";
  root.appendChild(inner);
  let page = document.createElement("div");
  page.className = "a4-page";
  inner.appendChild(page);
  let pageStart = partials[0].top;
  for (const p of partials) {
    if (p.top + p.h > pageStart + capacity && page.childElementCount > 0) {
      page = document.createElement("div");
      page.className = "a4-page";
      inner.appendChild(page);
      pageStart = p.top;
    }
    const clone = (p.el as HTMLElement).cloneNode(true) as HTMLElement;
    clone.style.position = "static";
    clone.style.top = "";
    clone.style.left = "";
    clone.style.margin = "0";
    // Normalize to the printable A4 width so the page is full-width whatever
    // the live canvas width was. The svg gets a viewBox so its content scales.
    const svg = clone.querySelector("svg.at-surface-svg");
    if (svg) {
      const w = parseFloat(svg.getAttribute("width") || "") || p.el.clientWidth || surfaceW;
      const h = parseFloat(svg.getAttribute("height") || "") || p.h;
      svg.setAttribute("viewBox", `0 0 ${w} ${h}`);
      svg.setAttribute("width", String(Math.round(A4_PRINTABLE_WIDTH_PX)));
      svg.setAttribute("height", String(Math.round(h * scale)));
    }
    clone.style.width = `${Math.round(A4_PRINTABLE_WIDTH_PX)}px`;
    clone.style.height = `${Math.round(p.h * scale)}px`;
    page.appendChild(clone);
  }
  return root;
}

/** Print the current alphaTab rendering to PDF via the browser's print dialog.
 * The rendering already reflects the chosen Layout / Notation / Instrument. A
 * print-only clone, paginated into A4 pages cut between systems, is attached to
 * the body while `window.print()` runs (the `printing-score` class makes the
 * @media print rules show only that clone), then removed after printing.
 *
 * In the player, lazy loading may have detached off-screen systems: when an api
 * is given and lazy loading is on, it is disabled and a full render is awaited
 * first so the print clone contains every system. */
export async function printScoreToPdf(
  container: HTMLElement,
  api?: AlphaTabApi | null,
): Promise<void> {
  if (api && api.settings.core.enableLazyLoading) {
    api.settings.core.enableLazyLoading = false;
    await new Promise<void>((resolve) => {
      const fallback = window.setTimeout(resolve, 10000);
      api.renderFinished.on(() => {
        window.clearTimeout(fallback);
        resolve();
      });
      // updateSettings() only applies the settings — the full re-render must be
      // requested explicitly with render(), otherwise off-screen (detached)
      // systems stay missing from the print clone.
      api.updateSettings();
      api.render();
    });
  }
  const root = buildPrintRoot(container);
  if (!root) return;
  document.body.appendChild(root);
  document.body.classList.add("printing-score");
  window.addEventListener(
    "afterprint",
    () => {
      root.remove();
      document.body.classList.remove("printing-score");
    },
    { once: true },
  );
  window.print();
}
