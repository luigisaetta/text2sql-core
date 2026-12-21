"use client";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { ThemeButton } from "./ThemeButton";

const PAGES = [
  { href: "/admin", label: "Overview" },
  { href: "/admin/requests", label: "Problem requests" },
  { href: "/admin/tables", label: "Tables" },
];

export const DAY_CHOICES = [1, 7, 30];

/** The frame of the admin pages: title, tabs, the period and the Refresh button. */
export function AdminShell({
  title,
  description,
  days,
  onDays,
  onRefresh,
  error,
  children,
}: {
  title: string;
  description: string;
  days: number;
  onDays: (days: number) => void;
  onRefresh: () => void;
  error: string;
  children: React.ReactNode;
}) {
  const path = usePathname();
  return (
    <div className="min-h-screen bg-slate-50 text-slate-900">
      <div className="mx-auto max-w-6xl space-y-6 px-4 py-8 sm:px-8">
        <header className="space-y-4">
          <div className="flex flex-wrap items-end justify-between gap-3">
            <div>
              <Link href="/" className="text-xs text-indigo-600 dark:text-indigo-400 hover:underline">
                ← Conversation
              </Link>
              <h1 className="mt-1 text-2xl font-semibold tracking-tight">{title}</h1>
              <p className="text-sm text-slate-500">{description}</p>
            </div>
            <div className="flex items-center gap-2">
              <ThemeButton />
              <select
                value={days}
                onChange={(e) => onDays(Number(e.target.value))}
                aria-label="Period"
                className="rounded-lg border border-slate-200 bg-surface px-3 py-2 text-sm text-slate-700 shadow-sm"
              >
                {DAY_CHOICES.map((choice) => (
                  <option key={choice} value={choice}>
                    {choice === 1 ? "Last 24 hours" : `Last ${choice} days`}
                  </option>
                ))}
              </select>
              <button
                onClick={onRefresh}
                className="rounded-lg border border-slate-200 bg-surface px-3 py-2 text-sm font-medium text-slate-700 shadow-sm hover:bg-slate-50"
              >
                Refresh
              </button>
            </div>
          </div>
          <nav className="flex gap-1 border-b border-slate-200">
            {PAGES.map((page) => (
              <Link
                key={page.href}
                href={page.href}
                className={`-mb-px border-b-2 px-3 py-2 text-sm ${
                  path === page.href
                    ? "border-indigo-600 font-medium text-indigo-700 dark:text-indigo-400"
                    : "border-transparent text-slate-500 hover:text-slate-700"
                }`}
              >
                {page.label}
              </Link>
            ))}
          </nav>
        </header>
        {error && <p className="rounded-lg bg-rose-50 px-3 py-2 text-sm text-rose-700 ring-1 ring-rose-200">{error}</p>}
        {children}
      </div>
    </div>
  );
}

/** A number with its label. */
export function Tile({ label, value, note }: { label: string; value: string; note?: string }) {
  return (
    <div className="rounded-xl border border-slate-200 bg-surface px-4 py-3 shadow-sm">
      <p className="text-[11px] font-semibold tracking-wider text-slate-400 uppercase">{label}</p>
      <p className="mt-1 text-2xl font-semibold text-slate-900 tabular-nums">{value}</p>
      {note && <p className="text-xs text-slate-500">{note}</p>}
    </div>
  );
}
