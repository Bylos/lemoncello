import { useEffect, useState } from "react";

/**
 * Open/closed state of the players' settings panel (notation: layout, notation,
 * mixer, soundfont; PDF: fit, audio track). Wide screens: side panel on the
 * right, open by default. Narrow screens (tablet/phone, <= 1024px): panel
 * stacked above the score, closed by default — the fixed-width side panel would
 * squeeze the score to nothing on a phone. A single transport bar button toggles
 * it in both layouts; crossing the breakpoint restores the automatic default of
 * the new mode (open on wide, closed on narrow), dropping any manual toggle.
 * The panel and its button are hidden in fullscreen via CSS
 * (.settings-panel / .settings-toggle).
 */
export function useSettingsPanel() {
  const [isNarrow, setIsNarrow] = useState(
    () => window.matchMedia("(max-width: 1024px)").matches,
  );
  const [openOverride, setOpenOverride] = useState<boolean | null>(null);
  const open = openOverride ?? !isNarrow;

  useEffect(() => {
    const mq = window.matchMedia("(max-width: 1024px)");
    const onChange = (e: MediaQueryListEvent) => {
      setIsNarrow(e.matches);
      setOpenOverride(null);
    };
    mq.addEventListener("change", onChange);
    return () => mq.removeEventListener("change", onChange);
  }, []);

  const toggle = () => setOpenOverride(!open);

  return { open, toggle };
}
