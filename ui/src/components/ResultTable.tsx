"use client";
import type { Rows } from "@/lib/types";

// Years and ids read wrong with a thousands separator ("2,001"): shown as they are.
const PLAIN_NUMBER = /(YEAR|ANNO|_ID$|^ID$)/i;

function format(value: unknown, column = ""): string {
  if (value === null || value === undefined) return "—";
  if (typeof value === "number" && Number.isInteger(value) && PLAIN_NUMBER.test(column)) return String(value);
  if (typeof value === "number") {
    return Number.isInteger(value)
      ? value.toLocaleString()
      : value.toLocaleString(undefined, { maximumFractionDigits: 2 });
  }
  return String(value);
}

function toCsv({ columns, rows }: Rows): string {
  const cell = (value: unknown) => {
    const text = value === null || value === undefined ? "" : String(value);
    return /[",\n]/.test(text) ? `"${text.replaceAll('"', '""')}"` : text;
  };
  return [columns, ...rows].map((row) => row.map(cell).join(",")).join("\n");
}

/** The rows of the query, with a sticky header and a CSV download. */
export function ResultTable({ data }: { data: Rows }) {
  const download = () => {
    const url = URL.createObjectURL(new Blob([toCsv(data)], { type: "text/csv" }));
    const link = document.createElement("a");
    link.href = url;
    link.download = "result.csv";
    link.click();
    URL.revokeObjectURL(url);
  };
  return (
    <div className="overflow-hidden rounded-xl border border-slate-200 bg-surface">
      <div className="flex items-center justify-between border-b border-slate-100 px-3 py-1.5 text-xs text-slate-500">
        <span>
          {data.rows.length.toLocaleString()} {data.rows.length === 1 ? "row" : "rows"}
          {data.truncated && <span className="ml-1 text-amber-600 dark:text-amber-400">(cut at the row limit)</span>}
        </span>
        <button onClick={download} className="rounded-md px-2 py-0.5 hover:bg-slate-100 hover:text-slate-800">
          Download CSV
        </button>
      </div>
      <div className="max-h-96 overflow-auto">
        <table className="w-full text-left text-[13px]">
          <thead className="sticky top-0 bg-slate-50 text-xs uppercase tracking-wide text-slate-500">
            <tr>
              {data.columns.map((column) => (
                <th key={column} className="px-3 py-2 font-semibold whitespace-nowrap">{column}</th>
              ))}
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100">
            {data.rows.map((row, i) => (
              <tr key={i} className="hover:bg-indigo-50/40">
                {row.map((value, j) => (
                  <td key={j} className={`px-3 py-1.5 whitespace-nowrap ${typeof value === "number" ? "text-right tabular-nums" : ""}`}>
                    {format(value, data.columns[j])}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
