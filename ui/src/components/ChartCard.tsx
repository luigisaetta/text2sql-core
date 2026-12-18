"use client";
import { useRef, useState } from "react";
import type { ChartSpec, ChartStep } from "@/lib/types";
import { copyChart, downloadChart } from "@/lib/chartImage";
import type { Language } from "@/lib/language";
import { type ChartPick, DataChart } from "./DataChart";
import { ResultTable } from "./ResultTable";

const button = "rounded-md px-2 py-0.5 text-xs text-slate-500 hover:bg-slate-100 hover:text-slate-800";

/** The clicked point in words, e.g. "MONTH 12 · CHANNEL Shop". */
function pickLabel(spec: ChartSpec, pick: ChartPick): string {
  const x = `${spec.x} ${pick.x}`;
  return pick.series && spec.series ? `${x} · ${spec.series} ${pick.series}` : x;
}

/** The follow-up question for a clicked point: the agent picks the dimension to split by.
 *
 * It is written in the language of the conversation, so that the agent answers in it.
 */
export function drillQuestion(spec: ChartSpec, pick: ChartPick, language: Language): string {
  const withSeries = Boolean(pick.series && spec.series);
  if (language === "it") {
    const point = withSeries ? `${spec.x} = ${pick.x} e ${spec.series} = ${pick.series}` : `${spec.x} = ${pick.x}`;
    const chart = spec.title ? `del grafico "${spec.title}"` : "dell'ultimo grafico";
    return `Approfondisci ${point} ${chart}: scomponi questo valore secondo la dimensione più utile.`;
  }
  const point = withSeries ? `${spec.x} = ${pick.x} and ${spec.series} = ${pick.series}` : `${spec.x} = ${pick.x}`;
  const chart = spec.title ? `"${spec.title}"` : "the last chart";
  return `Drill down into ${point} of ${chart}: break this value down by the most useful dimension.`;
}

export interface DrillActions {
  onAsk: (question: string) => void; // send the follow-up question now
  onEdit: (question: string) => void; // put it in the question box, to change it first
  busy: boolean; // the agent is answering: a question cannot be sent
  language: Language; // of the conversation, for the text of the question
}

/** A chart of the conversation, with a table view, a copy as image and a PNG download.
 *
 * A click on the chart proposes a drill-down question on the clicked point.
 */
export function ChartCard({ chart, drill }: { chart: ChartStep; drill?: DrillActions }) {
  const [table, setTable] = useState(false);
  const [notice, setNotice] = useState("");
  const [pick, setPick] = useState<ChartPick | null>(null);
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
    <figure className="rounded-xl border border-slate-200 bg-surface p-3">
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
          <DataChart spec={spec} data={chart.rows} onPick={drill && spec.chart !== "scatter" ? setPick : undefined} />
        </div>
      )}
      {drill && !table && pick && (
        <div className="mt-2 flex items-center gap-2 rounded-lg bg-indigo-50 px-3 py-1.5 text-xs text-indigo-900 ring-1 ring-indigo-100">
          <span className="min-w-0 truncate">
            Drill down into <span className="font-semibold">{pickLabel(spec, pick)}</span>
          </span>
          <span className="ml-auto flex shrink-0 items-center gap-1">
            <button
              className="rounded-md bg-indigo-600 px-2 py-0.5 font-medium text-white hover:bg-indigo-500 disabled:bg-slate-300"
              disabled={drill.busy}
              title={drillQuestion(spec, pick, drill.language)}
              onClick={() => {
                drill.onAsk(drillQuestion(spec, pick, drill.language));
                setPick(null);
              }}
            >
              Ask
            </button>
            <button
              className="rounded-md px-2 py-0.5 hover:bg-indigo-100"
              title="Put the question in the box, to change it before sending"
              onClick={() => {
                drill.onEdit(drillQuestion(spec, pick, drill.language));
                setPick(null);
              }}
            >
              Edit
            </button>
            <button className="rounded-md px-1.5 py-0.5 hover:bg-indigo-100" aria-label="Close" onClick={() => setPick(null)}>
              ×
            </button>
          </span>
        </div>
      )}
      {drill && !table && !pick && spec.chart !== "scatter" && (
        <p className="mt-1 text-[11px] text-slate-400">Click a bar, a slice or a point to drill down.</p>
      )}
      {spec.truncated && (
        <p className="mt-1 text-[11px] text-slate-400">The rows were cut at the row limit: the chart shows the first ones.</p>
      )}
    </figure>
  );
}
