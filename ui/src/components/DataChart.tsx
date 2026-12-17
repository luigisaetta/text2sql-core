"use client";
import {
  Area,
  AreaChart,
  Bar,
  BarChart,
  CartesianGrid,
  Legend,
  Cell,
  Line,
  LineChart,
  Pie,
  PieChart,
  type PieLabelRenderProps,
  ResponsiveContainer,
  Scatter,
  ScatterChart,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import type { ChartSpec, Rows } from "@/lib/types";

// Legends keep the order of the data (itemSorter null), the same order as the colors.
// Categorical slots in a fixed order (checked for color-vision deficiencies as a set):
// a series keeps its slot, colors are never cycled. At most 8 series (3 for scatter).
const SERIES = ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17", "#6a4ce2", "#ec4647"];
const SURFACE = "#ffffff";
const INK = "#666666"; // axis ticks, legend
const GRID = "#ebebeb";
const BASELINE = "#c2c2c2";

const compact = new Intl.NumberFormat(undefined, { notation: "compact", maximumFractionDigits: 1 });
const full = new Intl.NumberFormat(undefined, { maximumFractionDigits: 2 });

function formatValue(value: unknown): string {
  return typeof value === "number" ? full.format(value) : String(value ?? "—");
}

type Datum = Record<string, string | number | null>;

/** A point clicked on a chart: its x value and, with a series column, its series. */
export interface ChartPick {
  x: string;
  series?: string;
}

type OnPick = (pick: ChartPick) => void;

type TipItem = { name?: unknown; value?: unknown; color?: string; payload?: { fill?: string } };

/** Tooltip: text in the text inks, the series color only on the swatch beside it. */
function TooltipBox({ active, payload, label }: { active?: boolean; payload?: readonly TipItem[]; label?: unknown }) {
  if (!active || !payload?.length) return null;
  return (
    <div className="rounded-lg border border-slate-200 bg-white px-3 py-2 text-xs shadow-md">
      {label !== undefined && label !== "" && <p className="mb-1 font-semibold text-slate-800">{String(label)}</p>}
      {payload.map((item, i) => (
        <p key={i} className="flex items-center gap-2 text-slate-600">
          <span className="h-2 w-2 shrink-0 rounded-full" style={{ background: item.color ?? item.payload?.fill }} />
          <span>{String(item.name ?? "")}</span>
          <span className="ml-auto pl-3 font-medium text-slate-900 tabular-nums">{formatValue(item.value)}</span>
        </p>
      ))}
    </div>
  );
}

const tip = (props: { active?: boolean; payload?: readonly unknown[]; label?: unknown }) => (
  <TooltipBox active={props.active} payload={props.payload as TipItem[]} label={props.label} />
);

/** The rows as Recharts data: one object per x; with a series column, one key per series. */
export function chartData(spec: ChartSpec, data: Rows): { points: Datum[]; keys: string[] } {
  const col = (name: string) => data.columns.indexOf(name);
  const x = col(spec.x);
  if (!spec.series) {
    const points = data.rows.map((row) => {
      const point: Datum = { [spec.x]: row[x] as string | number };
      for (const y of spec.y) point[y] = row[col(y)] as number | null;
      return point;
    });
    return { points, keys: spec.y };
  }
  // pivot: x values and series values in order of first appearance
  const s = col(spec.series);
  const y = col(spec.y[0]);
  const byX = new Map<string, Datum>();
  const keys: string[] = [];
  for (const row of data.rows) {
    const xValue = row[x] as string | number;
    const key = String(row[s]);
    if (!keys.includes(key)) keys.push(key);
    const point = byX.get(String(xValue)) ?? { [spec.x]: xValue };
    point[key] = row[y] as number | null;
    byX.set(String(xValue), point);
  }
  return { points: [...byX.values()], keys };
}

// Under vertical bars every category name must fit, or Recharts hides some of them: long
// names, or too many characters in all, make the bars horizontal.
const VERTICAL_LABEL_CHARS = 10;
const VERTICAL_TOTAL_CHARS = 48;

/** Horizontal bars when there are many categories or long names. */
function horizontal(spec: ChartSpec, points: Datum[]): boolean {
  if (spec.chart !== "bar" && spec.chart !== "stacked_bar") return false;
  const longest = Math.max(...points.map((p) => String(p[spec.x]).length));
  return points.length > 10 || longest > VERTICAL_LABEL_CHARS || points.length * longest > VERTICAL_TOTAL_CHARS;
}

// Category names longer than this are cut on the axis (the tooltip has the whole name).
const LABEL_CHARS = 28;
const shortLabel = (value: unknown) => {
  const text = String(value);
  return text.length > LABEL_CHARS ? `${text.slice(0, LABEL_CHARS - 1)}…` : text;
};

const percent = new Intl.NumberFormat(undefined, { style: "percent", maximumFractionDigits: 1 });

/** The share of a slice, outside the ring, in the text ink (not in the slice color). */
function sliceLabel({ x, y, textAnchor, percent: share }: PieLabelRenderProps) {
  return (
    <text x={x} y={y} textAnchor={textAnchor} dominantBaseline="central" fill="#191919" fontSize={13} fontWeight={600}>
      {percent.format(share ?? 0)}
    </text>
  );
}

/** One part of a whole per row: a ring with the shares written beside the slices. */
function Donut({ spec, data, onPick }: { spec: ChartSpec; data: Rows; onPick?: OnPick }) {
  const x = data.columns.indexOf(spec.x);
  const y = data.columns.indexOf(spec.y[0]);
  const slices = data.rows.map((row) => ({ name: String(row[x]), value: row[y] as number }));
  return (
    <ResponsiveContainer width="100%" height={320}>
      <PieChart margin={{ top: 8, right: 8, bottom: 8, left: 8 }}>
        <Pie
          data={slices}
          dataKey="value"
          nameKey="name"
          innerRadius="55%"
          outerRadius="80%"
          startAngle={90}
          endAngle={-270}
          stroke={SURFACE}
          strokeWidth={2}
          label={sliceLabel}
          labelLine={false}
          isAnimationActive={false}
          onClick={(slice) => onPick?.({ x: String(slice.name) })}
          cursor={onPick ? "pointer" : undefined}
        >
          {slices.map((slice, i) => (
            <Cell key={slice.name} fill={SERIES[i]} />
          ))}
        </Pie>
        <Tooltip content={tip} />
        <Legend itemSorter={null} iconType="circle" iconSize={8} wrapperStyle={{ fontSize: 12, color: INK }} />
      </PieChart>
    </ResponsiveContainer>
  );
}

const axisProps = {
  tick: { fill: INK, fontSize: 12 },
  tickLine: false,
  axisLine: { stroke: BASELINE },
};

/** One chart of the rows of a query, drawn as the agent asked (make_chart).
 *
 * With onPick, a click on a bar, a slice or a point of a line or area calls it with the
 * clicked x value (and the series of a bar); scatter points are not clickable.
 */
export function DataChart({ spec, data, onPick }: { spec: ChartSpec; data: Rows; onPick?: OnPick }) {
  const { points, keys } = chartData(spec, data);
  const legend = keys.length > 1 ? <Legend itemSorter={null} iconType="circle" iconSize={8} wrapperStyle={{ fontSize: 12, color: INK }} /> : null;
  const tooltip = <Tooltip content={tip} cursor={{ fill: "rgba(0,0,0,0.04)" }} />;
  const grid = <CartesianGrid stroke={GRID} vertical={false} />;
  const yAxis = <YAxis {...axisProps} axisLine={false} tickFormatter={(v) => compact.format(v)} width={56} />;
  const xAxis = <XAxis dataKey={spec.x} {...axisProps} minTickGap={12} />;
  const margin = { top: 8, right: 16, bottom: 4, left: 0 };

  if (spec.chart === "line" || spec.chart === "area") {
    const area = spec.chart === "area";
    const Chart = area ? AreaChart : LineChart;
    return (
      <ResponsiveContainer width="100%" height={320}>
        <Chart
          data={points}
          margin={margin}
          onClick={(state) => {
            if (onPick && state.activeLabel !== undefined) onPick({ x: String(state.activeLabel) });
          }}
          style={onPick ? { cursor: "pointer" } : undefined}
        >
          {grid}
          {xAxis}
          {yAxis}
          <Tooltip content={tip} cursor={{ stroke: BASELINE }} />
          {legend}
          {keys.map((key, i) =>
            area ? (
              <Area key={key} dataKey={key} name={key} type="monotone" stroke={SERIES[i]} strokeWidth={2} fill={SERIES[i]} fillOpacity={0.12} activeDot={{ r: 4, stroke: SURFACE, strokeWidth: 2 }} />
            ) : (
              <Line key={key} dataKey={key} name={key} type="monotone" stroke={SERIES[i]} strokeWidth={2} dot={points.length <= 12 ? { r: 3, fill: SERIES[i], strokeWidth: 0 } : false} activeDot={{ r: 4, stroke: SURFACE, strokeWidth: 2 }} />
            ),
          )}
        </Chart>
      </ResponsiveContainer>
    );
  }

  if (spec.chart === "donut") return <Donut spec={spec} data={data} onPick={onPick} />;

  if (spec.chart === "scatter") {
    const s = spec.series ? data.columns.indexOf(spec.series) : -1;
    const x = data.columns.indexOf(spec.x);
    const y = data.columns.indexOf(spec.y[0]);
    const groups = s < 0 ? [spec.y[0]] : [...new Set(data.rows.map((row) => String(row[s])))];
    return (
      <ResponsiveContainer width="100%" height={320}>
        <ScatterChart margin={margin}>
          <CartesianGrid stroke={GRID} />
          <XAxis dataKey="x" type="number" name={spec.x} {...axisProps} tickFormatter={(v) => compact.format(v)} />
          <YAxis dataKey="y" type="number" name={spec.y[0]} {...axisProps} axisLine={false} tickFormatter={(v) => compact.format(v)} width={56} />
          <Tooltip content={tip} cursor={{ strokeDasharray: "3 3" }} />
          {groups.length > 1 && legend}
          {groups.map((group, i) => (
            <Scatter
              key={group}
              name={group}
              fill={SERIES[i]}
              stroke={SURFACE}
              strokeWidth={1}
              data={data.rows
                .filter((row) => s < 0 || String(row[s]) === group)
                .map((row) => ({ x: row[x], y: row[y] }))}
            />
          ))}
        </ScatterChart>
      </ResponsiveContainer>
    );
  }

  // bar and stacked_bar
  const stacked = spec.chart === "stacked_bar";
  const sideways = horizontal(spec, points);
  const height = sideways ? Math.max(240, points.length * (keys.length > 1 && !stacked ? 16 * keys.length + 12 : 36) + 48) : 320;
  const end = (i: number): [number, number, number, number] => {
    // rounded data end only on the outer segment of a stack
    if (stacked && i < keys.length - 1) return [0, 0, 0, 0];
    return sideways ? [0, 4, 4, 0] : [4, 4, 0, 0];
  };
  return (
    <ResponsiveContainer width="100%" height={height}>
      <BarChart data={points} layout={sideways ? "vertical" : "horizontal"} margin={margin} barGap={2} barCategoryGap="20%">
        <CartesianGrid stroke={GRID} vertical={sideways} horizontal={!sideways} />
        {sideways ? (
          <>
            <XAxis type="number" {...axisProps} tickFormatter={(v) => compact.format(v)} />
            <YAxis type="category" dataKey={spec.x} {...axisProps} width={200} interval={0} tickFormatter={shortLabel} />
          </>
        ) : (
          <>
            {/* every category label is shown: the short names fit (see horizontal) */}
            <XAxis dataKey={spec.x} {...axisProps} interval={0} />
            {yAxis}
          </>
        )}
        {tooltip}
        {legend}
        {keys.map((key, i) => (
          <Bar
            key={key}
            dataKey={key}
            name={key}
            fill={SERIES[i]}
            stackId={stacked ? "stack" : undefined}
            radius={end(i)}
            stroke={stacked ? SURFACE : undefined}
            strokeWidth={stacked ? 2 : 0}
            maxBarSize={48}
            cursor={onPick ? "pointer" : undefined}
            onClick={(item) =>
              // keys are series values with a series column, measure names without one
              onPick?.({ x: String(item.payload?.[spec.x]), series: spec.series ? key : undefined })
            }
          />
        ))}
      </BarChart>
    </ResponsiveContainer>
  );
}
