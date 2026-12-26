"use client";
import Link from "next/link";
import { useState } from "react";
import { Bar, BarChart, CartesianGrid, Legend, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { AdminShell, Tile } from "@/components/AdminShell";
import { type Overview, useAdminView } from "@/lib/admin";
import { useDarkMode } from "@/lib/theme";

// two series in the fixed slot order of the charts (DataChart): requests without a problem, problems
const LIGHT = { ok: "#257de0", problem: "#f47230", surface: "#ffffff", ink: "#666666", grid: "#ebebeb" };
const DARK = { ok: "#338ced", problem: "#e76624", surface: "#0f172a", ink: "#9c9c9c", grid: "#303030" };

/** Requests by day, the problems stacked on the others. */
function DaysChart({ data }: { data: Overview }) {
  const colors = useDarkMode() ? DARK : LIGHT;
  const rows = data.by_day.map((row) => ({ day: row.day.slice(5), ok: row.requests - row.problems, problems: row.problems }));
  if (rows.length === 0) return <p className="py-10 text-center text-sm text-slate-400">No request in the period.</p>;
  return (
    <ResponsiveContainer width="100%" height={240}>
      <BarChart data={rows} margin={{ top: 8, right: 8, bottom: 0, left: -16 }}>
        <CartesianGrid vertical={false} stroke={colors.grid} />
        <XAxis dataKey="day" tick={{ fill: colors.ink, fontSize: 12 }} tickLine={false} axisLine={{ stroke: colors.grid }} />
        <YAxis allowDecimals={false} tick={{ fill: colors.ink, fontSize: 12 }} tickLine={false} axisLine={false} />
        <Tooltip cursor={{ fill: "rgba(127,127,127,0.08)" }} contentStyle={{ fontSize: 12 }} />
        <Legend wrapperStyle={{ fontSize: 12, color: colors.ink }} />
        <Bar dataKey="ok" name="No problem" stackId="r" fill={colors.ok} stroke={colors.surface} strokeWidth={2} maxBarSize={36} />
        <Bar dataKey="problems" name="Problems" stackId="r" fill={colors.problem} stroke={colors.surface} strokeWidth={2} radius={[4, 4, 0, 0]} maxBarSize={36} />
      </BarChart>
    </ResponsiveContainer>
  );
}

/** The admin overview: totals, requests by day and how often each signal appears. */
export default function AdminOverviewPage() {
  const [days, setDays] = useState(7);
  const { data, error, reload } = useAdminView<Overview>("overview", { days });
  const totals = data?.totals;
  return (
    <AdminShell
      title="Overview"
      description="The requests of the agent: how many had a problem, and which signals they show."
      days={days}
      onDays={setDays}
      onRefresh={reload}
      error={error}
      source={data?.source}
    >
      {data && totals && (
        <>
          <div className="grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-6">
            <Tile
              label="Requests"
              value={totals.requests.toLocaleString()}
              note={`${totals.queries.toLocaleString()} queries${totals.running ? ` · ${totals.running} running` : ""}`}
            />
            <Tile label="Problems" value={totals.problems.toLocaleString()} note={`${totals.problem_pct}% of the requests`} />
            <Tile label="Thumbs down" value={totals.thumbs_down.toLocaleString()} />
            <Tile label="Thumbs up" value={totals.thumbs_up.toLocaleString()} />
            <Tile label="Tokens" value={totals.avg_tokens.toLocaleString()} note="per request" />
            <Tile label="Average time" value={`${totals.avg_elapsed_s} s`} />
          </div>
          <section className="rounded-xl border border-slate-200 bg-surface p-4 shadow-sm">
            <h2 className="mb-2 text-sm font-semibold text-slate-700">Requests by day</h2>
            <DaysChart data={data} />
          </section>
          <section className="overflow-hidden rounded-xl border border-slate-200 bg-surface shadow-sm">
            <h2 className="px-4 pt-4 text-sm font-semibold text-slate-700">Signals</h2>
            <p className="px-4 pb-2 text-xs text-slate-500">
              Clues of a problem: a request scores the sum of the weights of its signals, and counts as a problem from 2.
            </p>
            <table className="w-full text-left text-sm">
              <thead className="bg-slate-50 text-[11px] tracking-wider text-slate-500 uppercase">
                <tr>
                  <th className="px-4 py-2 font-semibold">Signal</th>
                  <th className="px-4 py-2 text-right font-semibold">Weight</th>
                  <th className="px-4 py-2 text-right font-semibold">Requests</th>
                </tr>
              </thead>
              <tbody>
                {data.signals.map((signal) => (
                  <tr key={signal.code} className="border-t border-slate-100">
                    <td className="px-4 py-2">
                      {signal.count > 0 ? (
                        <Link href={`/admin/requests?signal=${signal.code}&days=${days}`} className="text-indigo-600 dark:text-indigo-400 hover:underline">
                          {signal.text}
                        </Link>
                      ) : (
                        <span className="text-slate-500">{signal.text}</span>
                      )}
                    </td>
                    <td className="px-4 py-2 text-right tabular-nums text-slate-500">{signal.weight}</td>
                    <td className="px-4 py-2 text-right tabular-nums">{signal.count.toLocaleString()}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </section>
        </>
      )}
    </AdminShell>
  );
}
