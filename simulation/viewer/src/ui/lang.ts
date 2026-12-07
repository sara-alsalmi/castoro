/** App language: the top bar switch (saved), else the browser language. One site-wide setting later. */
export type Lang = "en" | "ar";

export const LANG_KEY = "takween.lang";

export function appLang(): Lang {
  // dev only: ?lang=ar / ?lang=en to check both languages without changing the browser
  if (import.meta.env.DEV) {
    const q = new URLSearchParams(location.search).get("lang");
    if (q === "ar" || q === "en") return q;
  }
  const saved = localStorage.getItem(LANG_KEY);
  if (saved === "ar" || saved === "en") return saved;
  return (navigator.language || "").toLowerCase().startsWith("ar") ? "ar" : "en";
}
