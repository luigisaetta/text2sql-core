"use client";
import type { ActivityQuery, ActivityRequest } from "@/lib/activity";

const k = (n: number) => (n >= 10000 ? `${(n / 1000).toFixed(1)}k` : n.toLocaleString());

/** One generate_sql call of a request, with its execution. */
export function QueryDetail({ query, index }: { query: ActivityQuery; index: number }) {
  const outcome = !query.valid
    ? `not valid${query.error ? `: ${query.error}` : ""}`
    : query.execute_error
      ? `execution failed: ${query.execute_error}`
      : query.executed
        ? `${query.row_count?.toLocaleString()} rows${query.truncated ? " (cut at the limit)" : ""} · ${query.execute_s?.toFixed(2)} s`
        : "not executed";
  return (
    <div className="space-y-1.5 rounded-lg border border-slate-200 bg-surface p-3">
      <p className="text-xs text-slate-500">
        <span className="font-semibold text-slate-700">Query {index}</span> · “{query.question}”
      </p>
      <p className="text-xs text-slate-500">
        {query.attempts} {query.attempts === 1 ? "attempt" : "attempts"} · generated in {query.generate_s.toFixed(2)} s ·{" "}
        {k(query.tokens.input_tokens)} in · {k(query.tokens.output_tokens)} out · {outcome}
      </p>
      {query.tables.length > 0 && (
        <p className="font-mono text-[11px] text-slate-500">
          {query.tables.join(", ")}
          {query.search_score != null && <span className="font-sans"> · best search score {query.search_score.toFixed(2)}</span>}
        </p>
      )}
      {query.sql && (
        <pre className="max-h-64 overflow-auto rounded-md bg-zinc-900 p-3 text-[12px] leading-relaxed text-zinc-100">{query.sql}</pre>
      )}
    </div>
  );
}

/** Everything a request did: the queries, the tokens and the answer. */
export function RequestDetail({ request }: { request: ActivityRequest }) {
  const { agent_tokens: agent, sql_tokens: sql } = request;
  return (
    <div className="space-y-3 bg-slate-50 px-4 py-3">
      <p className="text-xs text-slate-500">
        Agent: {agent.calls} LLM calls · {k(agent.input_tokens)} in · {k(agent.output_tokens)} out
        {agent.reasoning_tokens > 0 && <> · {k(agent.reasoning_tokens)} reasoning</>} — text2sql: {sql.calls} LLM calls ·{" "}
        {k(sql.input_tokens)} in · {k(sql.output_tokens)} out
        {request.thread_id && <> — conversation <span className="font-mono">{request.thread_id.slice(-8)}</span></>}
      </p>
      {request.queries.map((query, i) => (
        <QueryDetail key={i} query={query} index={i + 1} />
      ))}
      {request.tool_errors.map((error, i) => (
        <p key={i} className="rounded-lg bg-rose-50 px-3 py-2 text-xs text-rose-700 ring-1 ring-rose-200">{error}</p>
      ))}
      {request.feedback != null && (
        <p className="text-xs text-slate-600">
          Feedback: {request.feedback === 1 ? "👍" : "👎"}
          {request.feedback_note && <> · “{request.feedback_note}”</>}
        </p>
      )}
      {request.answer && (
        <div>
          <p className="mb-1 text-[11px] font-semibold tracking-wider text-slate-400 uppercase">Answer</p>
          <p className="text-sm whitespace-pre-wrap text-slate-700">{request.answer}</p>
        </div>
      )}
    </div>
  );
}
