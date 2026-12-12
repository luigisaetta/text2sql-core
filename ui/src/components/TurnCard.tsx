"use client";
import type { Turn } from "@/lib/types";
import { Answer } from "./Answer";
import { ResultTable } from "./ResultTable";
import { SqlBlock } from "./SqlBlock";
import { StepRow } from "./StepRow";
import { TokenBar } from "./TokenBar";

function sqlDetail(turn: Turn) {
  const step = turn.sqlStep;
  if (step.status === "running" && step.question && step.question !== turn.question) {
    return <>Question: “{step.question}”</>;
  }
  if (step.status === "done") {
    return (
      <span className="flex flex-wrap items-center gap-1.5">
        {step.tables?.map((table) => (
          <span key={table} className="rounded-md bg-slate-100 px-1.5 py-0.5 font-mono text-[11px] text-slate-600">{table}</span>
        ))}
        <span>
          · {step.attempts} {step.attempts === 1 ? "attempt" : "attempts"} · {step.elapsedS?.toFixed(1)} s
        </span>
      </span>
    );
  }
  if (step.status === "failed") return <span className="text-rose-600">{step.error ?? "no valid SQL"}</span>;
  return null;
}

function execDetail(turn: Turn) {
  const step = turn.execStep;
  if (step.status === "done") {
    return (
      <>
        {step.rowCount?.toLocaleString()} {step.rowCount === 1 ? "row" : "rows"}
        {step.truncated && " (cut at the row limit)"} · {step.elapsedS?.toFixed(2)} s
      </>
    );
  }
  if (step.status === "failed") return <span className="text-rose-600">{step.error}</span>;
  return null;
}

/** One question and everything the agent did for it. */
export function TurnCard({ turn }: { turn: Turn }) {
  const answerStatus = turn.finished ? (turn.error ? "failed" : "done") : turn.answering ? "running" : "pending";
  return (
    <article className="space-y-4">
      <div className="flex justify-end">
        <p className="max-w-[80%] rounded-2xl rounded-br-md bg-indigo-600 px-4 py-2.5 text-[15px] text-white shadow-sm">
          {turn.question}
        </p>
      </div>
      <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
        <StepRow index={1} title="Generate the SQL" status={turn.sqlStep.status} detail={sqlDetail(turn)} />
        <StepRow index={2} title="Execute the query" status={turn.execStep.status} detail={execDetail(turn)} />
        <StepRow index={3} title="Answer" status={answerStatus} last />
        <div className="space-y-3 pl-10">
          {turn.sqlStep.sql && <SqlBlock sql={turn.sqlStep.sql} />}
          {turn.rows && <ResultTable data={turn.rows} />}
          {turn.answer && <Answer text={turn.answer} streaming={!turn.finished} />}
          {turn.error && (
            <p className="rounded-lg bg-rose-50 px-3 py-2 text-sm text-rose-700 ring-1 ring-rose-200">{turn.error}</p>
          )}
          <TokenBar sql={turn.sqlTokens} agent={turn.agentTokens} elapsedMs={turn.elapsedMs} />
        </div>
      </div>
    </article>
  );
}
