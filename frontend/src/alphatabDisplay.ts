import { model } from "@coderline/alphatab";

/** Notation display mode: alphaTab exposes showTablature / showStandardNotation per
 * stave (track.staves) — mutating them + api.render() switches the rendering live. */
export type DisplayMode = "tab" | "standard" | "both";

/** Per-stave display capabilities, snapshotted from the flags the file itself declares:
 * a MuseScore file without tablature cannot render tab (forcing the flag makes alphaTab
 * throw), a pure-tab Guitar Pro stave cannot render standard notation. */
export interface StaveCaps {
  tab: boolean;
  std: boolean;
}

export function applyDisplayMode(
  score: model.Score,
  mode: DisplayMode,
  caps: WeakMap<object, StaveCaps>,
) {
  for (const t of score.tracks) {
    for (const st of t.staves) {
      const cap = caps.get(st) ?? { tab: st.showTablature, std: st.showStandardNotation };
      if (mode === "both") {
        // Each stave as authored by the file.
        st.showTablature = cap.tab;
        st.showStandardNotation = cap.std;
      } else if (mode === "tab") {
        // Tab-only where the stave supports it, standard notation otherwise.
        st.showTablature = cap.tab;
        st.showStandardNotation = !cap.tab;
      } else {
        // Standard-only where the stave supports it, tablature otherwise.
        st.showStandardNotation = cap.std;
        st.showTablature = !cap.std;
      }
    }
  }
}

/** Fall back to an applicable mode when the requested one is not available. */
export function pickMode(mode: DisplayMode, avail: StaveCaps): DisplayMode {
  const ok = (m: DisplayMode) =>
    m === "tab" ? avail.tab : m === "standard" ? avail.std : avail.tab && avail.std;
  if (ok(mode)) return mode;
  if (ok("both")) return "both";
  return avail.tab ? "tab" : "standard";
}
