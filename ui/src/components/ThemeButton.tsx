"use client";
import { setDark, useDarkMode } from "@/lib/theme";
import { Moon, Sun } from "./icons";

/** Switch between light and dark mode. */
export function ThemeButton({ className = "" }: { className?: string }) {
  const dark = useDarkMode();
  const label = dark ? "Light mode" : "Dark mode";
  return (
    <button
      type="button"
      onClick={() => setDark(!dark)}
      title={label}
      aria-label={label}
      className={`flex h-8 w-8 items-center justify-center rounded-lg text-slate-500 hover:bg-slate-100 hover:text-slate-800 ${className}`}
    >
      {dark ? <Sun /> : <Moon />}
    </button>
  );
}
