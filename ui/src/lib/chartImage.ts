// The chart of a ChartCard as a PNG image, to paste into slides or documents.
//
// Recharts draws the plot as one SVG, but the legend is HTML beside it, so the image is
// composed on a canvas: the title, the plot SVG, then the legend items drawn as text.
// The image has the colors of the mode on screen: a dark chart gives a dark image.
import { isDark } from "./theme";

const SCALE = 2; // sharp on high-density screens and when enlarged in a slide
const PADDING = 16;
const TITLE_SIZE = 16;
const LEGEND_SIZE = 12;
const LEGEND_ROW = 20;
// background, title and legend of the image, in light and dark mode (see DataChart)
const LIGHT = { background: "#ffffff", ink: "#191919", legend: "#666666" };
const DARK = { background: "#0f172a", ink: "#efefef", legend: "#9c9c9c" };
// Web fonts are not available inside an SVG drawn as an image: use a font every system has.
const FONT = "Helvetica, Arial, sans-serif";

type LegendItem = { name: string; color: string };

/** The plot SVG of a chart: the one of the Recharts wrapper, not the legend icons. */
function plotSvg(container: HTMLElement): SVGSVGElement | null {
  return container.querySelector(".recharts-wrapper > svg.recharts-surface");
}

/** The legend items of a chart, with the color of their icon. */
function legendItems(container: HTMLElement): LegendItem[] {
  const items = [...container.querySelectorAll(".recharts-legend-item")];
  return items.map((item) => {
    const icon = item.querySelector("path, circle, rect");
    return {
      name: item.querySelector(".recharts-legend-item-text")?.textContent ?? "",
      color: icon?.getAttribute("fill") || icon?.getAttribute("stroke") || "#9c9c9c",
    };
  });
}

/** Load an SVG element as an image, with the portable font. */
function svgImage(svg: SVGSVGElement, width: number, height: number): Promise<HTMLImageElement> {
  const copy = svg.cloneNode(true) as SVGSVGElement;
  copy.setAttribute("xmlns", "http://www.w3.org/2000/svg");
  copy.setAttribute("width", String(width));
  copy.setAttribute("height", String(height));
  copy.style.fontFamily = FONT;
  const text = new XMLSerializer().serializeToString(copy);
  return new Promise((resolve, reject) => {
    const image = new Image();
    image.onload = () => resolve(image);
    image.onerror = () => reject(new Error("The chart could not be drawn as an image."));
    image.src = `data:image/svg+xml;charset=utf-8,${encodeURIComponent(text)}`;
  });
}

/** Split the legend items into rows that fit the width, measured with the canvas font. */
function legendRows(context: CanvasRenderingContext2D, items: LegendItem[], width: number): LegendItem[][] {
  const rows: LegendItem[][] = [];
  let row: LegendItem[] = [];
  let used = 0;
  for (const item of items) {
    const size = itemWidth(context, item);
    if (row.length && used + size > width) {
      rows.push(row);
      row = [];
      used = 0;
    }
    row.push(item);
    used += size;
  }
  if (row.length) rows.push(row);
  return rows;
}

/** Width of one legend item: dot, gap, name and the space before the next item. */
function itemWidth(context: CanvasRenderingContext2D, item: LegendItem): number {
  return 8 + 6 + context.measureText(item.name).width + 16;
}

/** Draw the legend rows centered, from the given top. */
function drawLegend(context: CanvasRenderingContext2D, rows: LegendItem[][], width: number, top: number, ink: string) {
  context.font = `${LEGEND_SIZE}px ${FONT}`;
  context.textBaseline = "middle";
  rows.forEach((row, r) => {
    const rowWidth = row.reduce((sum, item) => sum + itemWidth(context, item), 0) - 16;
    let x = (width - rowWidth) / 2;
    const y = top + r * LEGEND_ROW + LEGEND_ROW / 2;
    for (const item of row) {
      context.fillStyle = item.color;
      context.beginPath();
      context.arc(x + 4, y, 4, 0, 2 * Math.PI);
      context.fill();
      context.fillStyle = ink;
      context.fillText(item.name, x + 14, y);
      x += itemWidth(context, item);
    }
  });
}

/**
 * The chart in the container as a PNG, with the title on top and the legend below.
 *
 * Throws when the container holds no chart or the drawing fails.
 */
export async function chartPng(container: HTMLElement, title: string): Promise<Blob> {
  const svg = plotSvg(container);
  if (!svg) throw new Error("No chart to export.");
  const box = svg.getBoundingClientRect();
  const plot = await svgImage(svg, box.width, box.height);

  const width = box.width + 2 * PADDING;
  const canvas = document.createElement("canvas");
  const context = canvas.getContext("2d");
  if (!context) throw new Error("The browser cannot draw the image.");
  context.font = `${LEGEND_SIZE}px ${FONT}`;
  const rows = legendRows(context, legendItems(container), box.width);
  const titleHeight = title ? TITLE_SIZE + 12 : 0;
  const legendHeight = rows.length ? rows.length * LEGEND_ROW + 4 : 0;
  // The Recharts legend sits inside the plot box: its height is drawn over by our own legend.
  const htmlLegend = container.querySelector(".recharts-legend-wrapper")?.getBoundingClientRect().height ?? 0;
  const plotHeight = box.height - htmlLegend;
  const height = PADDING + titleHeight + plotHeight + legendHeight + PADDING;

  canvas.width = Math.round(width * SCALE);
  canvas.height = Math.round(height * SCALE);
  context.scale(SCALE, SCALE);
  const colors = isDark() ? DARK : LIGHT;
  context.fillStyle = colors.background;
  context.fillRect(0, 0, width, height);

  if (title) {
    context.fillStyle = colors.ink;
    context.font = `600 ${TITLE_SIZE}px ${FONT}`;
    context.textBaseline = "top";
    context.fillText(title, PADDING, PADDING);
  }
  const top = PADDING + titleHeight;
  context.drawImage(plot, 0, 0, box.width, plotHeight, PADDING, top, box.width, plotHeight);
  drawLegend(context, rows, width, top + plotHeight + 4, colors.legend);

  return new Promise((resolve, reject) => {
    canvas.toBlob((blob) => (blob ? resolve(blob) : reject(new Error("The image could not be created."))), "image/png");
  });
}

/** Copy the chart to the clipboard as a PNG image, ready to paste. */
export async function copyChart(container: HTMLElement, title: string): Promise<void> {
  // Images can be copied only on a secure page (https or localhost) of a browser that allows it.
  if (!navigator.clipboard?.write || typeof ClipboardItem === "undefined") {
    throw new Error("This browser cannot copy images: use PNG.");
  }
  try {
    // The promise goes inside the ClipboardItem: Safari requires the write to start
    // within the click, before the image is ready.
    await navigator.clipboard.write([new ClipboardItem({ "image/png": chartPng(container, title) })]);
  } catch {
    throw new Error("The browser did not allow the copy: use PNG.");
  }
}

/** Download the chart as a PNG file. */
export async function downloadChart(container: HTMLElement, title: string, name: string): Promise<void> {
  const url = URL.createObjectURL(await chartPng(container, title));
  const link = document.createElement("a");
  link.href = url;
  link.download = `${name}.png`;
  document.body.appendChild(link);
  link.click();
  link.remove();
  // Revoked later: revoking right after the click can cancel the download.
  setTimeout(() => URL.revokeObjectURL(url), 10_000);
}
