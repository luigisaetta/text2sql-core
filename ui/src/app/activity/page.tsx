"use client";
import Link from "next/link";
import { Fragment, useCallback, useEffect, useState } from "react";
import { ThemeButton } from "@/components/ThemeButton";
import { type ActivityQuery, type ActivityRequest, type ActivityResponse, hasError, totalTokens } from "@/lib/activity";

type Filter = "all" | "requeried" | "corrected" | "errors";

const FILTERS: { value: Filter; label: string }[] = [
  { value: "all", label: "All" },
  { value: "requeried", label: "Re-queried" },
  { value: "corrected", label: "SQL corrected" },
  { value: "errors", label: "Errors" },
];

const k = (n: number) => (n >= 10000 ? `${(n / 1000).toFixed(1)}k` : n.toLocaleString());
const time = (iso: string) => new Date(iso).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" });
const day = (iso: string) => new Date(iso).toLocaleDateString();

function matches(request: ActivityRequest, filter: Filter, search: string): boolean {
  if (filter === "requeried" && !request.requeried) return false;
  if (filter === "corrected" && !request.corrected) return false;
  if (filter === "errors" && !hasError(request)) return false;
  if (!search) return true;
  const text = [request.question, ...request.queries.map((query) => query.question)].join(" ").toLowerCase();
  return text.includes(search.toLowerCase());
}

/** A number with its label, at the top of the page. */
function Tile({ label, value, note }: { label: string; value: string; note?: string }) {
  return (
    <div className="rounded-xl border border-slate-200 bg-surface px-4 py-3 shadow-sm">
      <p className="text-[11px] font-semibold tracking-wider text-slate-400 uppercase">{label}</p>
      <p className="mt-1 text-2xl font-semibold text-slate-900 tabular-nums">{value}</p>
      {note && <p className="text-xs text-slate-500">{note}</p>}
    </div>
  );
}

/** The totals of the requests shown. */
function Summary({ requests }: { requests: ActivityRequest[] }) {
  const done = requests.filter((request) => request.elapsed_s !== null);
  const seconds = done.reduce((sum, request) => sum + (request.elapsed_s ?? 0), 0);
  const tokens = requests.reduce((sum, request) => sum + totalTokens(request), 0);
  const queries = requests.reduce((sum, request) => sum + request.queries.length, 0);
  const requeried = requests.filter((request) => request.requeried).length;
  const corrected = requests.filter((request) => request.corrected).length;
  const errors = requests.filter(hasError).length;
  const share = (n: number) => (requests.length ? `${Math.round((100 * n) / requests.length)}% of the requests` : undefined);
  return (
    <div className="grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-6">
      <Tile label="Requests" value={requests.length.toLocaleString()} note={queries === 1 ? "1 query" : `${queries} queries`} />
      <Tile label="Tokens" value={k(tokens)} note={requests.length ? `${k(Math.round(tokens / requests.length))} per request` : undefined} />
      <Tile label="Average time" value={done.length ? `${(seconds / done.length).toFixed(1)} s` : "—"} />
      <Tile label="Re-queried" value={requeried.toLocaleString()} note={share(requeried)} />
      <Tile label="SQL corrected" value={corrected.toLocaleString()} note={share(corrected)} />
      <Tile label="Errors" value={errors.toLocaleString()} note={share(errors)} />
    </div>
  );
}

function Badge({ children, tone }: { children: React.ReactNode; tone: "amber" | "violet" | "rose" | "slate" | "teal" }) {
  const tones = {
    amber: "bg-amber-50 text-amber-800 ring-amber-200",
    violet: "bg-violet-50 text-violet-800 ring-violet-200",
    rose: "bg-rose-50 text-rose-700 ring-rose-200",
    slate: "bg-slate-100 text-slate-600 ring-slate-200",
    teal: "bg-teal-50 text-teal-800 ring-teal-200",
  };
  return <span className={`rounded-full px-2 py-0.5 text-[11px] font-medium ring-1 ${tones[tone]}`}>{children}</span>;
}

/** What the request did, as badges: the text says it, the color only helps. */
function Badges({ request }: { request: ActivityRequest }) {
  return (
    <div className="flex flex-wrap gap-1">
      {request.status === "running" && <Badge tone="slate">Running</Badge>}
      {request.requeried && <Badge tone="amber">Re-queried</Badge>}
      {request.corrected && <Badge tone="violet">SQL corrected</Badge>}
      {hasError(request) && <Badge tone="rose">Error</Badge>}
      {request.charts > 0 && <Badge tone="teal">{request.charts === 1 ? "Chart" : `${request.charts} charts`}</Badge>}
      {request.described && <Badge tone="slate">Schema</Badge>}
      {request.no_tools && request.status !== "running" && <Badge tone="slate">No tools</Badge>}
    </div>
  );
}

/** One generate_sql call of a request, with its execution. */
function QueryDetail({ query, index }: { query: ActivityQuery; index: number }) {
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
      {query.tables.length > 0 && <p className="font-mono text-[11px] text-slate-500">{query.tables.join(", ")}</p>}
      {query.sql && (
        <pre className="max-h-64 overflow-auto rounded-md bg-zinc-900 p-3 text-[12px] leading-relaxed text-zinc-100">{query.sql}</pre>
      )}
    </div>
  );
}

/** Everything a request did: the queries, the tokens and the answer. */
function RequestDetail({ request }: { request: ActivityRequest }) {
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
      {request.answer && (
        <div>
          <p className="mb-1 text-[11px] font-semibold tracking-wider text-slate-400 uppercase">Answer</p>
          <p className="text-sm whitespace-pre-wrap text-slate-700">{request.answer}</p>
        </div>
      )}
    </div>
  );
}

/** The requests of the agent kept in its memory: totals, filters and the details of each. */
export default function ActivityPage() {
  const [data, setData] = useState<ActivityResponse | null>(null);
  const [error, setError] = useState("");
  const [filter, setFilter] = useState<Filter>("all");
  const [search, setSearch] = useState("");
  const [open, setOpen] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      const response = await fetch("/api/activity");
      const body = await response.json();
      if (!response.ok) throw new Error(body.detail ?? `HTTP ${response.status}`);
      setData(body);
      setError("");
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : String(failure));
    }
  }, []);

  useEffect(() => {
    // read the activity once when the page opens; the Refresh button reads it again
    const first = setTimeout(load, 0);
    return () => clearTimeout(first);
  }, [load]);

  const requests = data?.requests ?? [];
  const shown = requests.filter((request) => matches(request, filter, search.trim()));

  return (
    <div className="min-h-screen bg-slate-50 text-slate-900">
      <div className="mx-auto max-w-6xl space-y-6 px-4 py-8 sm:px-8">
        <header className="flex flex-wrap items-end justify-between gap-3">
          <div>
            <Link href="/" className="text-xs text-indigo-600 dark:text-indigo-400 hover:underline">
              ← Conversation
            </Link>
            <h1 className="mt-1 text-2xl font-semibold tracking-tight">Activity</h1>
            <p className="text-sm text-slate-500">
              The last requests of the agent, kept in the memory of its server: they are lost when it restarts.
            </p>
          </div>
          <div className="flex items-center gap-2">
            <ThemeButton />
            <button onClick={load} className="rounded-lg border border-slate-200 bg-surface px-3 py-2 text-sm font-medium text-slate-700 shadow-sm hover:bg-slate-50">
              Refresh
            </button>
          </div>
        </header>

        {error && <p className="rounded-lg bg-rose-50 px-3 py-2 text-sm text-rose-700 ring-1 ring-rose-200">{error}</p>}
        {data && !data.enabled && (
          <p className="rounded-lg bg-amber-50 px-3 py-2 text-sm text-amber-800 ring-1 ring-amber-200">
            The activity is off: set <span className="font-mono">[agent] activity_size</span> above 0 in config.toml and restart the agent.
          </p>
        )}

        {data?.enabled && (
          <>
            <Summary requests={shown} />
            <div className="flex flex-wrap items-center gap-2">
              {FILTERS.map((option) => (
                <button
                  key={option.value}
                  onClick={() => setFilter(option.value)}
                  className={`rounded-full px-3 py-1 text-[13px] ring-1 ${
                    filter === option.value ? "bg-indigo-600 text-white ring-indigo-600" : "bg-surface text-slate-600 ring-slate-200 hover:ring-indigo-300"
                  }`}
                >
                  {option.label}
                </button>
              ))}
              <input
                value={search}
                onChange={(e) => setSearch(e.target.value)}
                placeholder="Search the questions…"
                className="ml-auto w-64 rounded-lg border border-slate-200 bg-surface px-3 py-1.5 text-sm outline-none focus:border-indigo-400"
              />
            </div>

            <div className="overflow-hidden rounded-xl border border-slate-200 bg-surface shadow-sm">
              <table className="w-full text-left text-sm">
                <thead className="bg-slate-50 text-[11px] tracking-wider text-slate-500 uppercase">
                  <tr>
                    <th className="px-4 py-2 font-semibold">Time</th>
                    <th className="px-4 py-2 font-semibold">Question</th>
                    <th className="px-4 py-2 text-right font-semibold">Queries</th>
                    <th className="px-4 py-2 text-right font-semibold">Tokens</th>
                    <th className="px-4 py-2 text-right font-semibold">Seconds</th>
                    <th className="px-4 py-2 font-semibold">What happened</th>
                  </tr>
                </thead>
                <tbody>
                  {shown.length === 0 && (
                    <tr>
                      <td colSpan={6} className="px-4 py-6 text-center text-sm text-slate-400">
                        {requests.length ? "No request matches the filter." : "No request yet: ask a question in the conversation."}
                      </td>
                    </tr>
                  )}
                  {shown.map((request) => (
                    <Fragment key={request.id}>
                      <tr
                        onClick={() => setOpen(open === request.id ? null : request.id)}
                        className="cursor-pointer border-t border-slate-100 align-top hover:bg-indigo-50/40"
                      >
                        <td className="px-4 py-2.5 whitespace-nowrap text-slate-500 tabular-nums" title={day(request.started_at)}>
                          {time(request.started_at)}
                        </td>
                        <td className="max-w-md px-4 py-2.5">
                          <span className="mr-1 inline-block text-slate-400">{open === request.id ? "▾" : "▸"}</span>
                          {request.question}
                        </td>
                        <td className="px-4 py-2.5 text-right tabular-nums">{request.queries.length}</td>
                        <td className="px-4 py-2.5 text-right tabular-nums">{k(totalTokens(request))}</td>
                        <td className="px-4 py-2.5 text-right tabular-nums">{request.elapsed_s?.toFixed(1) ?? "—"}</td>
                        <td className="px-4 py-2.5">
                          <Badges request={request} />
                        </td>
                      </tr>
                      {open === request.id && (
                        <tr className="border-t border-slate-100">
                          <td colSpan={6}>
                            <RequestDetail request={request} />
                          </td>
                        </tr>
                      )}
                    </Fragment>
                  ))}
                </tbody>
              </table>
            </div>
          </>
        )}
      </div>
    </div>
  );
}
