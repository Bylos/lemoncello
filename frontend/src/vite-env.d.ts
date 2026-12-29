/// <reference types="vite/client" />
interface ImportMetaEnv {
  /** App version embedded at build time from pyproject.toml (M12 update check). */
  readonly VITE_APP_VERSION: string;
}
interface ImportMeta {
  readonly env: ImportMetaEnv;
}
/// <reference types="vite-plugin-pwa/client" />
/// <reference types="vite-plugin-pwa/react" />
