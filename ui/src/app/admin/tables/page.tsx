"use client";
import { useState } from "react";
import { AdminShell } from "@/components/AdminShell";
import { type Source, type TableRow, useAdminView } from "@/lib/admin";

/** How each table was found and used, and how often it was in a problem request. */
export default function AdminTablesPage() {
  const [days, setDays] = useState(7);
  const { data, error, reload } = useAdminView<{ tables: TableRow[]; source: Source }>("tables", { days });
  const tables = data?.tables ?? [];
  return (
    <AdminShell
      title="Tables"
      description="For each table: how many requests had it in the prompt, how often the SQL used it, and how often it was in a problem request. A table often in problems is a candidate for a hint or a better summary."
      days={days}
      onDays={setDays}
      onRefresh={reload}
      error={error}
      source={data?.source}
    >
      <div className="overflow-hidden rounded-xl border border-slate-200 bg-surface shadow-sm">
        <table className="w-full text-left text-sm">
          <thead className="bg-slate-50 text-[11px] tracking-wider text-slate-500 uppercase">
            <tr>
              <th className="px-4 py-2 font-semibold">Table</th>
              <th className="px-4 py-2 text-right font-semibold">Requests</th>
              <th className="px-4 py-2 text-right font-semibold" title="queries with the table in the prompt">In the prompt</th>
              <th className="px-4 py-2 text-right font-semibold" title="share of those queries whose SQL names the table">Used by the SQL</th>
              <th className="px-4 py-2 text-right font-semibold">In problems</th>
              <th className="px-4 py-2 text-right font-semibold">Thumbs down</th>
            </tr>
          </thead>
          <tbody>
            {data && tables.length === 0 && (
              <tr>
                <td colSpan={6} className="px-4 py-6 text-center text-sm text-slate-400">
                  No query in the period.
                </td>
              </tr>
            )}
            {tables.map((table) => (
              <tr key={table.name} className="border-t border-slate-100">
                <td className="px-4 py-2 font-mono text-[13px]">{table.name}</td>
                <td className="px-4 py-2 text-right tabular-nums">{table.requests.toLocaleString()}</td>
                <td className="px-4 py-2 text-right tabular-nums">{table.in_prompt.toLocaleString()}</td>
                <td className="px-4 py-2 text-right tabular-nums">{table.used_pct}%</td>
                <td className="px-4 py-2 text-right tabular-nums">
                  {table.in_problems.toLocaleString()} <span className="text-slate-400">({table.problem_pct}%)</span>
                </td>
                <td className="px-4 py-2 text-right tabular-nums">{table.thumbs_down.toLocaleString()}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </AdminShell>
  );
}
