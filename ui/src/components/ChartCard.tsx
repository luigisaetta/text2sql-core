"use client";
import { useRef, useState } from "react";
import type { ChartStep } from "@/lib/types";
import { DataChart } from "./DataChart";
import { ResultTable } from "./ResultTable";

/** The chart as a standalone SVG text, with the page font and a white background. */
function svgText(container: HTMLDivElement | null): { text: string; width: number; height: number } | null {
  const svg = container?.querySelector("svg.recharts-surface");
  if (!svg) return null;
  const copy = svg.cloneNode(true) as SVGSVGElement;
  const { width, height } = svg.getBoundingClientRect();
  copy.setAttribute("xmlns", "http://www.w3.org/2000/svg");
  copy.setAttribute("width", String(width));
  copy.setAttribute("height", String(height));
  copy.style.fontFamily = getComputedStyle(svg).fontFamily;
  copy.style.background = "#ffffff";
  return { text: new XMLSerializer().serializeToString(copy), width, height };
}

function save(url: string, name: string) {
  const link = document.createElement("a");
  link.href = url;
  link.download = name;
  link.click();
}

function downloadSvg(container: HTMLDivElement | null, name: string) {
  const svg = svgText(container);
  if (!svg) return;
  const url = URL.createObjectURL(new Blob([svg.text], { type: "image/svg+xml" }));
  save(url, `${name}.svg`);
  URL.revokeObjectURL(url);
}

function downloadPng(container: HTMLDivElement | null, name: string) {
  const svg = svgText(container);
  if (!svg) return;
  const image = new Image();
  image.onload = () => {
    const scale = 2; // sharp on high-density screens and in slides
    const canvas = document.createElement("canvas");
    canvas.width = svg.width * scale;
    canvas.height = svg.height * scale;
    const context = canvas.getContext("2d")!;
    context.fillStyle = "#ffffff";
    context.fillRect(0, 0, canvas.width, canvas.height);
    context.scale(scale, scale);
    context.drawImage(image, 0, 0);
    save(canvas.toDataURL("image/png"), `${name}.png`);
  };
  image.src = `data:image/svg+xml;charset=utf-8,${encodeURIComponent(svg.text)}`;
}

const button = "rounded-md px-2 py-0.5 text-xs text-slate-500 hover:bg-slate-100 hover:text-slate-800";

/** A chart of the conversation, with a table view and downloads. */
export function ChartCard({ chart }: { chart: ChartStep }) {
  const [table, setTable] = useState(false);
  const container = useRef<HTMLDivElement>(null);
  const spec = chart.spec;
  if (!spec || !chart.rows) return null;
  const name = (spec.title || "chart").replace(/[^\p{L}\p{N}]+/gu, "_").slice(0, 60);
  return (
    <figure className="rounded-xl border border-slate-200 bg-white p-3">
      <div className="mb-2 flex items-center justify-between gap-2">
        <figcaption className="text-sm font-semibold text-slate-800">{spec.title}</figcaption>
        <div className="flex shrink-0 items-center gap-1">
          <button className={button} onClick={() => setTable(!table)}>
            {table ? "Chart" : "Table"}
          </button>
          {!table && (
            <>
              <button className={button} onClick={() => downloadSvg(container.current, name)}>SVG</button>
              <button className={button} onClick={() => downloadPng(container.current, name)}>PNG</button>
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
