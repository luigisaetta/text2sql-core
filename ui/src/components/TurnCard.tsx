"use client";
import { currentQuery, type Query, type Turn } from "@/lib/types";
import { Answer } from "./Answer";
import { ResultTable } from "./ResultTable";
import { SqlBlock } from "./SqlBlock";
import { StepRow } from "./StepRow";
import { TokenBar } from "./TokenBar";

function sqlDetail(turn: Turn, query: Query) {
  const step = query.sqlStep;
  const rewritten = turn.queries.length > 1;
  if (step.status === "running") {
    if (rewritten) return <>The agent is writing a new query after reading the result of the previous one.</>;
    if (step.question && step.question !== turn.question) return <>Question: “{step.question}”</>;
    return null;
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

function execDetail(query: Query) {
  const step = query.execStep;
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

/** A query the agent replaced with a new one: collapsed, with its SQL and its rows. */
function ReplacedQuery({ query, index }: { query: Query; index: number }) {
  const rows = query.execStep.rowCount;
  return (
    <details className="group rounded-xl border border-dashed border-slate-300 bg-slate-50/60 px-3 py-2">
      <summary className="cursor-pointer list-none text-xs text-slate-500 select-none">
        <span className="mr-1 inline-block transition group-open:rotate-90">▸</span>
        Query {index}, replaced by the agent
        {rows !== undefined && <> · {rows.toLocaleString()} {rows === 1 ? "row" : "rows"}</>}
        {query.sqlStep.status === "failed" && <> · not valid</>}
      </summary>
      <div className="mt-2 space-y-2">
        {query.sqlStep.sql && <SqlBlock sql={query.sqlStep.sql} />}
        {query.rows && <ResultTable data={query.rows} />}
      </div>
    </details>
  );
}

/** One question and everything the agent did for it. */
export function TurnCard({ turn }: { turn: Turn }) {
  const query = currentQuery(turn);
  const replaced = turn.queries.slice(0, -1);
  const number = turn.queries.length > 1 ? ` (query ${turn.queries.length})` : "";
  const answerStatus = turn.finished ? (turn.error ? "failed" : "done") : turn.answering ? "running" : "pending";
  return (
    <article className="space-y-4">
      <div className="flex justify-end">
        <p className="max-w-[80%] rounded-2xl rounded-br-md bg-indigo-600 px-4 py-2.5 text-[15px] text-white shadow-sm">
          {turn.question}
        </p>
      </div>
      <div className="rounded-2xl border border-slate-200 bg-white p-5 shadow-sm">
        <StepRow index={1} title={`Generate the SQL${number}`} status={query.sqlStep.status} detail={sqlDetail(turn, query)} />
        <StepRow index={2} title={`Execute the query${number}`} status={query.execStep.status} detail={execDetail(query)} />
        <StepRow index={3} title="Answer" status={answerStatus} last />
        <div className="space-y-3 pl-10">
          {replaced.map((old, i) => (
            <ReplacedQuery key={i} query={old} index={i + 1} />
          ))}
          {query.sqlStep.sql && <SqlBlock sql={query.sqlStep.sql} />}
          {query.rows && <ResultTable data={query.rows} />}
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
