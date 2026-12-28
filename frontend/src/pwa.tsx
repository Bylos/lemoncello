import { useEffect, useState } from "react";

import { useTranslation } from "react-i18next";

/** Minimal typing of BeforeInstallPromptEvent — not in the TS DOM lib. */
interface BeforeInstallPromptEvent extends Event {
  prompt: () => Promise<void>;
  userChoice: Promise<{ outcome: "accepted" | "dismissed" }>;
}

type InstallPlatform = "ios" | "macSafari" | "firefoxWin" | "firefoxOther" | "chromium" | "generic";

/** Best-effort platform detection to show the right manual install steps when the
 * browser offers no install prompt (Safari iOS/macOS, Firefox) or the prompt event
 * was not captured. Chromium-based browsers (Chrome/Edge/Opera) are covered by
 * beforeinstallprompt; they only land here when the installability criteria were
 * not met, hence the address-bar hint. */
function detectInstallPlatform(): InstallPlatform {
  const ua = navigator.userAgent;
  const isIOS =
    /iP(hone|ad|od)/.test(ua) ||
    (navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1); // iPadOS desktop UA
  if (isIOS) return "ios";
  if (/Firefox\//.test(ua)) {
    // Firefox's built-in web-apps install (the « Add tab to taskbar » button on the
    // URL bar) is Windows-only (Firefox >= 143; >= 150 from the Microsoft Store) — on
    // Linux/macOS the button does not exist and the modal points to PWAsForFirefox.
    return /Windows NT/.test(ua) ? "firefoxWin" : "firefoxOther";
  }
  if (/Macintosh/.test(ua) && /Safari\//.test(ua) && !/Chrome|Chromium|Edg|OPR/.test(ua)) {
    return "macSafari";
  }
  if (/Chrome|Chromium|Edg|OPR/.test(ua)) return "chromium";
  return "generic";
}

/** True when the app already runs installed (standalone window), not in a browser tab. */
function isRunningStandalone(): boolean {
  return (
    window.matchMedia("(display-mode: standalone)").matches ||
    window.matchMedia("(display-mode: minimal-ui)").matches ||
    window.matchMedia("(display-mode: fullscreen)").matches ||
    window.matchMedia("(display-mode: window-controls-overlay)").matches ||
    (navigator as unknown as { standalone?: boolean }).standalone === true // iOS Safari
  );
}

/** Reactive version of isRunningStandalone(): true only when the app runs as an
 * installed PWA (standalone window), not in a plain browser tab. M12: the offline
 * download toggle is PWA-only, exactly like the « Install » menu entry is
 * browser-only — offering offline downloads in a browser tab would be misleading. */
export function useIsStandalone(): boolean {
  const [standalone, setStandalone] = useState(isRunningStandalone);
  useEffect(() => {
    const mqs = ["standalone", "minimal-ui", "fullscreen", "window-controls-overlay"].map((m) =>
      window.matchMedia(`(display-mode: ${m})`),
    );
    const update = () => setStandalone(isRunningStandalone());
    for (const mq of mqs) mq.addEventListener("change", update);
    return () => {
      for (const mq of mqs) mq.removeEventListener("change", update);
    };
  }, []);
  return standalone;
}

// The per-platform help strings live in the dynamic i18n domain "pwa.help.*"
// declared in scripts/check-i18n-keys.mjs.
//
// No toast component anymore (user decision): updates reload open tabs
// automatically (registerType "autoUpdate" in vite.config.ts) and the
// offline-ready toast was removed — the SW registration itself is done by the
// inline script injected at build time (injectRegister "auto"), so no
// virtual:pwa-register hook is needed.

/** Install affordance state (M11), exposed for the user menu: the entry is offered
 * only in production builds when the app runs in a browser tab (not standalone).
 * One click on a Chromium-based browser triggers the native prompt; anywhere else
 * (or when the prompt event was not captured) the help modal explains the
 * browser's manual steps. */
export function useInstallPrompt() {
  const [deferredPrompt, setDeferredPrompt] = useState<BeforeInstallPromptEvent | null>(null);
  const [showHelp, setShowHelp] = useState(false);

  useEffect(() => {
    if (!import.meta.env.PROD) return;
    const onPrompt = (e: Event) => {
      e.preventDefault(); // keep the mini-infobar; we show our own menu entry instead
      setDeferredPrompt(e as BeforeInstallPromptEvent);
    };
    const onInstalled = () => setDeferredPrompt(null);
    window.addEventListener("beforeinstallprompt", onPrompt);
    window.addEventListener("appinstalled", onInstalled);
    return () => {
      window.removeEventListener("beforeinstallprompt", onPrompt);
      window.removeEventListener("appinstalled", onInstalled);
    };
  }, []);

  const available = import.meta.env.PROD && !isRunningStandalone();

  const open = async () => {
    if (deferredPrompt) {
      const ev = deferredPrompt;
      setDeferredPrompt(null);
      await ev.prompt();
      await ev.userChoice; // "accepted" also fires appinstalled; "dismissed" does nothing
      return;
    }
    setShowHelp(true);
  };

  return { available, open, showHelp, closeHelp: () => setShowHelp(false) };
}

/** Manual-install instructions modal, shown when the browser has no native prompt. */
export function InstallHelpModal({ open, onClose }: { open: boolean; onClose: () => void }) {
  const { t } = useTranslation();
  if (!open) return null;
  return (
    <div className="modal-backdrop" onClick={onClose}>
      <div className="modal" onClick={(e) => e.stopPropagation()}>
        <h3>{t("pwa.installTitle")}</h3>
        <p className="small">{t("pwa.installIntro")}</p>
        <p className="small">{t(`pwa.help.${detectInstallPlatform()}`)}</p>
        <div className="modal-actions">
          <button onClick={onClose}>{t("common.cancel")}</button>
        </div>
      </div>
    </div>
  );
}
