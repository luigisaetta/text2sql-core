"use client";
import { useEffect, useRef } from "react";
import { answerStatus, answerTitle, stepStatus, stepTitle } from "@/lib/progress";
import type { ChartStep, DescribeStep, Query, Step, Turn } from "@/lib/types";
import { SqlBlock } from "./SqlBlock";
import { StepRow } from "./StepRow";

const MAX_CHIPS = 12;

function Chips({ names }: { names: string[] }) {
  const shown = names.slice(0, MAX_CHIPS);
  return (
    <span className="flex flex-wrap items-center gap-1">
      {shown.map((name) => (
        <span key={name} className="rounded-md bg-slate-100 px-1.5 py-0.5 font-mono text-[11px] text-slate-600">
          {name}
        </span>
      ))}
      {names.length > shown.length && <span>+{names.length - shown.length} more</span>}
    </span>
  );
}

function describeDetail(step: DescribeStep) {
  const asked = step.requested ? `Tables: ${step.requested}` : step.topic ? `Topic: “${step.topic}”` : "All the tables";
  return (
    <div className="space-y-1">
      <p>{asked}</p>
      {step.tables && step.tables.length > 0 && <Chips names={step.tables} />}
      {step.missing && step.missing.length > 0 && <p className="text-rose-600 dark:text-rose-400">Not found: {step.missing.join(", ")}</p>}
      {step.error && <p className="text-rose-600 dark:text-rose-400">{step.error}</p>}
    </div>
  );
}

function generateDetail(turn: Turn, query: Query) {
  const step = query.sqlStep;
  return (
    <div className="space-y-2">
      {step.question && step.question !== turn.question && <p>Question: “{step.question}”</p>}
      {step.status === "done" && (
        <span className="flex flex-wrap items-center gap-1.5">
          <Chips names={step.tables ?? []} />
          <span>
            · {step.attempts} {step.attempts === 1 ? "attempt" : "attempts"} · {step.elapsedS?.toFixed(1)} s
          </span>
        </span>
      )}
      {step.status === "failed" && <p className="text-rose-600 dark:text-rose-400">{step.error ?? "no valid SQL"}</p>}
      {step.sql && <SqlBlock sql={step.sql} />}
    </div>
  );
}

function executeDetail(query: Query) {
  const step = query.execStep;
  if (step.status === "done") {
    return (
      <>
        {step.rowCount?.toLocaleString()} {step.rowCount === 1 ? "row" : "rows"}
        {step.truncated && " (cut at the row limit)"} · {step.elapsedS?.toFixed(2)} s
      </>
    );
  }
  if (step.status === "failed") return <span className="text-rose-600 dark:text-rose-400">{step.error}</span>;
  return null;
}

function chartDetail(chart: ChartStep) {
  if (chart.status === "failed") return <span className="text-rose-600 dark:text-rose-400">{chart.error}</span>;
  const spec = chart.spec;
  if (!spec) return chart.requested ? <>Type: {chart.requested.replace("_", " ")}</> : null;
  return (
    <span className="flex flex-wrap items-center gap-1">
      <span>{spec.chart.replace("_", " ")} ·</span>
      <span>x</span> <Chips names={[spec.x]} />
      <span>y</span> <Chips names={spec.y} />
      {spec.series && (
        <>
          <span>series</span> <Chips names={[spec.series]} />
        </>
      )}
    </span>
  );
}

function stepDetail(turn: Turn, step: Step) {
  if (step.kind === "describe") return describeDetail(step.describe);
  if (step.kind === "chart") return chartDetail(turn.charts[step.chart]);
  const query = turn.queries[step.query];
  return step.kind === "generate" ? generateDetail(turn, query) : executeDetail(query);
}

/** What the agent did for one question: its steps, the SQL and the timing. */
function TurnActivity({ turn, number }: { turn: Turn; number: number }) {
  return (
    <section className="rounded-xl border border-slate-200 bg-surface p-3 shadow-sm">
      <p className="mb-3 line-clamp-2 text-[13px] font-medium text-slate-700">
        <span className="mr-1.5 text-slate-400">#{number}</span>
        {turn.question}
      </p>
      {turn.steps.map((step, i) => (
        <StepRow
          key={i}
          index={i + 1}
          title={stepTitle(turn, step)}
          status={stepStatus(turn, step)}
          detail={stepDetail(turn, step)}
        />
      ))}
      <StepRow
        index={turn.steps.length + 1}
        title={answerTitle(turn)}
        status={answerStatus(turn)}
        detail={turn.elapsedMs !== undefined ? `${(turn.elapsedMs / 1000).toFixed(1)} s in all` : undefined}
        last
      />
    </section>
  );
}

/** The left panel: the progress of every question and the SQL the agent generated. */
export function ActivityPanel({ turns }: { turns: Turn[] }) {
  const bottom = useRef<HTMLDivElement>(null);
  useEffect(() => {
    bottom.current?.scrollIntoView({ behavior: "smooth", block: "end" });
  }, [turns]);

  if (turns.length === 0) {
    return (
      <p className="px-2 pt-6 text-center text-xs text-slate-400">
        The progress of each question and the SQL the agent generates appear here.
      </p>
    );
  }
  return (
    <div className="space-y-3">
      {turns.map((turn, i) => (
        <TurnActivity key={turn.id} turn={turn} number={i + 1} />
      ))}
      <div ref={bottom} />
    </div>
  );
}
