import i18n from "i18next";
import { initReactI18next } from "react-i18next";

import { ar } from "./locales/ar";
import { de } from "./locales/de";
import { en } from "./locales/en";
import { es } from "./locales/es";
import { fr } from "./locales/fr";
import { it } from "./locales/it";
import { ja } from "./locales/ja";
import { nl } from "./locales/nl";
import { pl } from "./locales/pl";
import { pt } from "./locales/pt";
import { ru } from "./locales/ru";
import { zh } from "./locales/zh";

export const SUPPORTED_LANGUAGES = [
  "en",
  "fr",
  "es",
  "de",
  "pt",
  "it",
  "nl",
  "pl",
  "ru",
  "ar",
  "zh",
  "ja",
] as const;
export type Language = (typeof SUPPORTED_LANGUAGES)[number];

/** Native names shown in the admin language selector. */
export const LANGUAGE_NAMES: Record<Language, string> = {
  en: "English",
  fr: "Français",
  es: "Español",
  de: "Deutsch",
  pt: "Português",
  it: "Italiano",
  nl: "Nederlands",
  pl: "Polski",
  ru: "Русский",
  ar: "العربية",
  zh: "中文 (简体)",
  ja: "日本語",
};

/** Languages rendered right-to-left. The UI chrome mirrors via the dir
 * attribute (styles.css is LTR-oriented, so RTL is functional but not
 * pixel-perfect); the score rendering surfaces (alphaTab, PDF viewer, print
 * clone) are explicitly forced back to LTR — notation reads left-to-right
 * worldwide, including in RTL locales. */
const RTL_LANGUAGES = new Set<string>(["ar"]);

const resources = {
  en: { translation: en },
  fr: { translation: fr },
  es: { translation: es },
  de: { translation: de },
  pt: { translation: pt },
  it: { translation: it },
  nl: { translation: nl },
  pl: { translation: pl },
  ru: { translation: ru },
  ar: { translation: ar },
  zh: { translation: zh },
  ja: { translation: ja },
};

const STORAGE_KEY = "lemoncello_language";

function readCachedLanguage(): string | null {
  try {
    return localStorage.getItem(STORAGE_KEY);
  } catch {
    // Storage unavailable (private mode / blocked cookies): no cache.
    return null;
  }
}

function cacheLanguage(language: string): void {
  try {
    localStorage.setItem(STORAGE_KEY, language);
  } catch {
    // Storage unavailable: the language simply is not cached.
  }
}

/** Set the document language and direction (RTL for Arabic). */
function applyDocumentLanguage(language: string): void {
  document.documentElement.lang = language;
  document.documentElement.dir = RTL_LANGUAGES.has(language) ? "rtl" : "ltr";
}

/**
 * Bootstrap the UI language BEFORE the first render: the instance-wide setting
 * (admin page) is read from the public GET /auth/config, with the localStorage
 * cache as a fallback when the API is unreachable and English as the last resort.
 * Backend error messages stay in English on purpose: they are developer-facing
 * (bug reports), not user-facing UI.
 */
export async function initI18n(): Promise<void> {
  let language = readCachedLanguage() ?? "en";
  try {
    // 5 s timeout: a hanging API must not keep the app on a blank page.
    const res = await fetch("/auth/config", { signal: AbortSignal.timeout(5000) });
    if (res.ok) {
      const config = (await res.json()) as { language?: unknown };
      if (typeof config.language === "string" && config.language !== "") {
        language = config.language;
      }
    }
  } catch {
    // API unreachable: keep the cached language.
  }
  cacheLanguage(language);
  applyDocumentLanguage(language);
  await i18n.use(initReactI18next).init({
    resources,
    lng: language,
    fallbackLng: "en",
    interpolation: { escapeValue: false }, // React already escapes
    react: { useSuspense: false }, // resources are bundled: never suspend
  });
}

/** Apply a language change immediately (admin page) and cache it. Other users
 * get the new language at their next page load (server-side setting). */
export async function applyLanguage(language: string): Promise<void> {
  cacheLanguage(language);
  applyDocumentLanguage(language);
  await i18n.changeLanguage(language);
}
