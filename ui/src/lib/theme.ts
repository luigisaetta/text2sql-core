// Light or dark mode: the class "dark" on <html>, chosen with the button of the UI and kept
// in localStorage; without a choice, the mode of the system. globals.css has the colors.
import { useSyncExternalStore } from "react";

import { THEME_KEY } from "./themeScript";

/** Whether the page is in dark mode now. */
export function isDark(): boolean {
  return document.documentElement.classList.contains("dark");
}

/** Switch the mode and remember the choice. */
export function setDark(dark: boolean): void {
  document.documentElement.classList.toggle("dark", dark);
  try {
    localStorage.setItem(THEME_KEY, dark ? "dark" : "light");
  } catch {
    // storage off (private mode): the choice lasts until the page is reloaded
  }
}

/** Call back when the class of <html> changes. */
function subscribe(callback: () => void): () => void {
  const observer = new MutationObserver(callback);
  observer.observe(document.documentElement, { attributes: true, attributeFilter: ["class"] });
  return () => observer.disconnect();
}

/** The current mode, updated when it changes (light during the server render). */
export function useDarkMode(): boolean {
  return useSyncExternalStore(subscribe, isDark, () => false);
}
