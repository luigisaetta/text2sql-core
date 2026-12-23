"use client";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { Alert, ArrowLeft, ChartBars, Cog, Database, TableGrid } from "./icons";
import { ThemeButton } from "./ThemeButton";

type Icon = (props: { className?: string }) => React.ReactNode;

// the navigation of the admin pages, in the side bar: statistics first, then settings
const GROUPS: { title: string; pages: { href: string; label: string; icon: Icon }[] }[] = [
  {
    title: "Statistics",
    pages: [
      { href: "/admin", label: "Overview", icon: ChartBars },
      { href: "/admin/requests", label: "Problem requests", icon: Alert },
      { href: "/admin/tables", label: "Tables", icon: TableGrid },
    ],
  },
  {
    title: "Configuration",
    pages: [{ href: "/admin/settings", label: "Settings", icon: Cog }],
  },
];

export const DAY_CHOICES = [1, 7, 30];

/** The side bar: the name of the app, the pages and the way back to the conversation. */
function SideNav({ path }: { path: string }) {
  return (
    <aside className="sticky top-0 hidden h-screen w-60 shrink-0 flex-col border-r border-slate-200 bg-slate-100/70 md:flex">
      <div className="flex items-center gap-2.5 border-b border-slate-200 bg-surface px-5 py-4">
        <span className="flex h-9 w-9 items-center justify-center rounded-xl bg-indigo-600 text-white shadow-sm">
          <Database />
        </span>
        <div className="min-w-0">
          <p className="text-sm font-semibold">text2sql agent</p>
          <p className="text-xs text-slate-400">Admin</p>
        </div>
        <ThemeButton className="ml-auto shrink-0" />
      </div>
      <nav className="flex-1 space-y-6 overflow-y-auto px-3 py-5">
        {GROUPS.map((group) => (
          <div key={group.title}>
            <p className="px-2 pb-2 text-[11px] font-semibold tracking-wider text-slate-400 uppercase">{group.title}</p>
            <ul className="space-y-0.5">
              {group.pages.map((page) => {
                const active = path === page.href;
                const PageIcon = page.icon;
                return (
                  <li key={page.href}>
                    <Link
                      href={page.href}
                      aria-current={active ? "page" : undefined}
                      className={`flex items-center gap-2.5 rounded-lg px-2.5 py-2 text-sm ${
                        active
                          ? "bg-surface font-medium text-indigo-700 shadow-sm ring-1 ring-slate-200"
                          : "text-slate-600 hover:bg-slate-200/60 hover:text-slate-900"
                      }`}
                    >
                      <PageIcon className={`h-4 w-4 ${active ? "text-indigo-600" : "text-slate-400"}`} />
                      {page.label}
                    </Link>
                  </li>
                );
              })}
            </ul>
          </div>
        ))}
      </nav>
      <div className="border-t border-slate-200 px-3 py-3">
        <Link href="/" className="flex items-center gap-2 rounded-lg px-2.5 py-2 text-sm text-slate-600 hover:bg-slate-200/60 hover:text-slate-900">
          <ArrowLeft className="h-4 w-4 text-slate-400" />
          Conversation
        </Link>
      </div>
    </aside>
  );
}

/** On small screens, where the side bar is hidden: the same pages as one row. */
function TopNav({ path }: { path: string }) {
  return (
    <nav className="flex gap-1 overflow-x-auto border-b border-slate-200 md:hidden">
      {GROUPS.flatMap((group) => group.pages).map((page) => (
        <Link
          key={page.href}
          href={page.href}
          className={`-mb-px shrink-0 border-b-2 px-3 py-2 text-sm ${
            path === page.href ? "border-indigo-600 font-medium text-indigo-700" : "border-transparent text-slate-500"
          }`}
        >
          {page.label}
        </Link>
      ))}
    </nav>
  );
}

/**
 * The frame of the admin pages: the side bar, the title and, for the statistics, the
 * period and the Refresh button.
 */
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
  days?: number;
  onDays?: (days: number) => void;
  onRefresh: () => void;
  error: string;
  children: React.ReactNode;
}) {
  const path = usePathname();
  return (
    <div className="flex min-h-screen bg-slate-50 text-slate-900">
      <SideNav path={path} />
      <main className="min-w-0 flex-1">
        <div className="mx-auto max-w-6xl space-y-6 px-4 py-8 sm:px-8">
          <TopNav path={path} />
          <header className="flex flex-wrap items-end justify-between gap-3">
            <div className="max-w-3xl">
              <h1 className="text-2xl font-semibold tracking-tight">{title}</h1>
              <p className="mt-1 text-sm text-slate-500">{description}</p>
            </div>
            <div className="flex items-center gap-2">
              {days !== undefined && onDays && (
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
              )}
              <button
                onClick={onRefresh}
                className="rounded-lg border border-slate-200 bg-surface px-3 py-2 text-sm font-medium text-slate-700 shadow-sm hover:bg-slate-50"
              >
                Refresh
              </button>
            </div>
          </header>
          {error && <p className="rounded-lg bg-rose-50 px-3 py-2 text-sm text-rose-700 ring-1 ring-rose-200">{error}</p>}
          {children}
        </div>
      </main>
    </div>
  );
}

/** A number with its label. */
export function Tile({ label, value, note }: { label: string; value: string; note?: string }) {
  return (
    <div className="rounded-xl border border-slate-200 bg-surface px-4 py-3 shadow-sm">
      <p className="text-[11px] font-semibold tracking-wider text-slate-400 uppercase">{label}</p>
      <p className="mt-1 truncate text-2xl font-semibold text-slate-900 tabular-nums" title={value}>{value}</p>
      {note && <p className="text-xs text-slate-500">{note}</p>}
    </div>
  );
}
