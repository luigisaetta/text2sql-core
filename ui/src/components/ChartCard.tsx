"use client";
import { useRef, useState } from "react";
import type { ChartStep } from "@/lib/types";
import { copyChart, downloadChart } from "@/lib/chartImage";
import { DataChart } from "./DataChart";
import { ResultTable } from "./ResultTable";

const button = "rounded-md px-2 py-0.5 text-xs text-slate-500 hover:bg-slate-100 hover:text-slate-800";

/** A chart of the conversation, with a table view, a copy as image and a PNG download. */
export function ChartCard({ chart }: { chart: ChartStep }) {
  const [table, setTable] = useState(false);
  const [notice, setNotice] = useState("");
  const container = useRef<HTMLDivElement>(null);
  const spec = chart.spec;
  if (!spec || !chart.rows) return null;
  const name = (spec.title || "chart").replace(/[^\p{L}\p{N}]+/gu, "_").slice(0, 60);

  /** Run an export and show its outcome for a few seconds. */
  async function exportChart(action: (element: HTMLElement) => Promise<void>, done: string) {
    if (!container.current) return;
    try {
      await action(container.current);
      setNotice(done);
    } catch (error) {
      setNotice(error instanceof Error ? error.message : "Export failed.");
    }
    setTimeout(() => setNotice(""), 3000);
  }
  return (
    <figure className="rounded-xl border border-slate-200 bg-white p-3">
      <div className="mb-2 flex items-center justify-between gap-2">
        <figcaption className="text-sm font-semibold text-slate-800">{spec.title}</figcaption>
        <div className="flex shrink-0 items-center gap-1">
          <button className={button} onClick={() => setTable(!table)}>
            {table ? "Chart" : "Table"}
          </button>
          {notice && <span className="text-xs text-slate-500">{notice}</span>}
          {!table && (
            <>
              <button
                className={button}
                title="Copy the chart as an image, to paste into slides or documents"
                onClick={() => exportChart((element) => copyChart(element, spec.title), "Copied")}
              >
                Copy
              </button>
              <button
                className={button}
                title="Download the chart as a PNG image"
                onClick={() => exportChart((element) => downloadChart(element, spec.title, name), "Downloaded")}
              >
                PNG
              </button>
            </>
          )}
        </div>
      </div>
      {table ? (
        <ResultTable data={chart.rows} />
      ) : (
        <div ref={container}>
          <DataChart spec={spec} data={chart.rows} />
        </div>
      )}
      {spec.truncated && (
        <p className="mt-1 text-[11px] text-slate-400">The rows were cut at the row limit: the chart shows the first ones.</p>
      )}
    </figure>
  );
}
