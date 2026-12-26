"use client";
import { useSearchParams } from "next/navigation";
import { Fragment, Suspense, useState } from "react";
import { AdminShell, DAY_CHOICES } from "@/components/AdminShell";
import { RequestDetail } from "@/components/RequestDetail";
import { totalTokens } from "@/lib/activity";
import { type AdminRequest, type Overview, type Source, useAdminView } from "@/lib/admin";

type View = "all" | "problems";

const VIEWS: { value: View; label: string }[] = [
  { value: "all", label: "All requests" },
  { value: "problems", label: "Problems only" },
];

const PROBLEM_SCORE = 2; // as signals.PROBLEM_SCORE of the agent

const k = (n: number) => (n >= 10000 ? `${(n / 1000).toFixed(1)}k` : n.toLocaleString());
const time = (iso: string) =>
  new Date(iso).toLocaleString([], { month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit" });

function Badge({ children, tone, title }: { children: React.ReactNode; tone: "rose" | "amber" | "slate" | "teal"; title?: string }) {
  const tones = {
    rose: "bg-rose-50 text-rose-700 ring-rose-200",
    amber: "bg-amber-50 text-amber-800 ring-amber-200",
    slate: "bg-slate-100 text-slate-600 ring-slate-200",
    teal: "bg-teal-50 text-teal-800 ring-teal-200",
  };
  return (
    <span title={title} className={`rounded-full px-2 py-0.5 text-[11px] font-medium ring-1 ${tones[tone]}`}>
      {children}
    </span>
  );
}

/** What happened in a request: its signals (the text says it, the weight sets the color), then what it did. */
function Badges({ request }: { request: AdminRequest }) {
  const running = request.status === "running";
  const noTools = request.no_tools && !running;
  if (!running && !noTools && request.signals.length === 0 && request.charts === 0 && !request.described) return null;
  return (
    <div className="flex flex-wrap gap-1">
      {running && <Badge tone="slate">running</Badge>}
      {request.signals.map((signal) => (
        <Badge key={signal.code} tone={signal.weight >= 4 ? "rose" : "amber"} title={`+${signal.weight} · ${signal.text}`}>
          {signal.code.replaceAll("_", " ")}
        </Badge>
      ))}
      {request.charts > 0 && <Badge tone="teal">{request.charts === 1 ? "chart" : `${request.charts} charts`}</Badge>}
      {request.described && <Badge tone="slate">schema</Badge>}
      {noTools && <Badge tone="slate">no tools</Badge>}
    </div>
  );
}

/** The problem score, colored from 2 (a problem) and from 4 (a serious one). */
function Score({ score }: { score: number }) {
  const tone = score >= 4 ? "text-rose-700" : score >= PROBLEM_SCORE ? "text-amber-700" : "text-slate-400";
  return <span className={`font-semibold tabular-nums ${tone}`}>{score}</span>;
}

function RequestsView() {
  const params = useSearchParams();
  const fromUrl = Number(params.get("days"));
  const [days, setDays] = useState(DAY_CHOICES.includes(fromUrl) ? fromUrl : 7);
  const [view, setView] = useState<View>(params.get("view") === "problems" ? "problems" : "all");
  const [signal, setSignal] = useState(params.get("signal") ?? "");
  const [text, setText] = useState("");
  const [query, setQuery] = useState("");
  const [open, setOpen] = useState<string | null>(null);
  const problems = view === "problems";
  const { data, error, reload } = useAdminView<{ requests: AdminRequest[]; source: Source }>("requests", {
    days,
    signal,
    q: query,
    min_score: problems ? PROBLEM_SCORE : 0,
    order: problems ? "score" : "time",
  });
  const signals = useAdminView<Overview>("overview", { days }).data?.signals ?? [];
  const requests = data?.requests ?? [];
  const filtered = Boolean(signal || query || problems);

  return (
    <AdminShell
      title="Requests"
      description="Every request of the agent, the newest first, with the signals of a problem. Problems only lists those with a score of 2 or more, the worst first. Open one to see its queries, tables and answer."
      days={days}
      onDays={setDays}
      onRefresh={reload}
      error={error}
      source={data?.source}
    >
      <div className="flex flex-wrap items-center gap-2">
        <div className="inline-flex rounded-lg bg-slate-100 p-0.5 ring-1 ring-slate-200" role="group" aria-label="Requests shown">
          {VIEWS.map((option) => (
            <button
              key={option.value}
              onClick={() => setView(option.value)}
              aria-pressed={view === option.value}
              className={`rounded-md px-3 py-1 text-[13px] ${
                view === option.value ? "bg-surface font-medium text-indigo-700 shadow-sm" : "text-slate-600 hover:text-slate-900"
              }`}
            >
              {option.label}
            </button>
          ))}
        </div>
        <select
          value={signal}
          onChange={(e) => setSignal(e.target.value)}
          aria-label="Signal"
          className="max-w-[14rem] rounded-lg border border-slate-200 bg-surface px-3 py-1.5 text-sm text-slate-700"
        >
          <option value="">Any signal</option>
          {signals.map((item) => (
            <option key={item.code} value={item.code}>
              {item.text} ({item.count})
            </option>
          ))}
        </select>
        <form
          className="ml-auto"
          onSubmit={(e) => {
            e.preventDefault();
            setQuery(text.trim());
          }}
        >
          <input
            value={text}
            onChange={(e) => setText(e.target.value)}
            placeholder="Search the questions… (Enter)"
            className="w-56 rounded-lg border border-slate-200 bg-surface px-3 py-1.5 text-sm outline-none focus:border-indigo-400"
          />
        </form>
      </div>
      {data && (
        <p className="-mt-3 text-xs text-slate-500">
          {requests.length === 1 ? "1 request" : `${requests.length.toLocaleString()} requests`}
          {filtered && " match the filters"}
        </p>
      )}
      <div className="overflow-x-auto rounded-xl border border-slate-200 bg-surface shadow-sm">
        <table className="w-full text-left text-sm">
          <thead className="bg-slate-50 text-[11px] tracking-wider text-slate-500 uppercase">
            <tr>
              <th className="px-4 py-2 font-semibold">Time</th>
              <th className="px-4 py-2 font-semibold">Question and what happened</th>
              <th className="px-4 py-2 text-right font-semibold">Queries</th>
              <th className="px-4 py-2 text-right font-semibold">Tokens</th>
              <th className="px-4 py-2 text-right font-semibold">Seconds</th>
              <th className="px-4 py-2 text-right font-semibold" title="Sum of the weights of the signals; a problem from 2">
                Score
              </th>
            </tr>
          </thead>
          <tbody>
            {data && requests.length === 0 && (
              <tr>
                <td colSpan={6} className="px-4 py-6 text-center text-sm text-slate-400">
                  {filtered ? "No request matches the filters in the period." : "No request in the period: ask a question in the conversation."}
                </td>
              </tr>
            )}
            {requests.map((request) => (
              <Fragment key={request.id}>
                <tr
                  onClick={() => setOpen(open === request.id ? null : request.id)}
                  className="cursor-pointer border-t border-slate-100 align-top hover:bg-indigo-50/40"
                >
                  <td className="px-4 py-2.5 whitespace-nowrap text-slate-500 tabular-nums">{time(request.started_at)}</td>
                  <td className="min-w-[16rem] px-4 py-2.5">
                    <span className="mr-1 inline-block text-slate-400">{open === request.id ? "▾" : "▸"}</span>
                    {request.question}
                    <div className="mt-1.5 empty:hidden">
                      <Badges request={request} />
                    </div>
                  </td>
                  <td className="px-4 py-2.5 text-right tabular-nums">{request.queries.length}</td>
                  <td className="px-4 py-2.5 text-right tabular-nums">{k(totalTokens(request))}</td>
                  <td className="px-4 py-2.5 text-right tabular-nums">{request.elapsed_s?.toFixed(1) ?? "—"}</td>
                  <td className="px-4 py-2.5 text-right">
                    <Score score={request.score} />
                  </td>
                </tr>
                {open === request.id && (
                  <tr className="border-t border-slate-100">
                    <td colSpan={6}>
                      {request.signals.length > 0 && (
                        <ul className="space-y-0.5 bg-slate-50 px-4 pt-3 text-xs text-slate-600">
                          {request.signals.map((item) => (
                            <li key={item.code}>
                              +{item.weight} · {item.text}
                            </li>
                          ))}
                        </ul>
                      )}
                      <RequestDetail request={request} />
                    </td>
                  </tr>
                )}
              </Fragment>
            ))}
          </tbody>
        </table>
      </div>
    </AdminShell>
  );
}

/** All the requests of the agent, with filters by problem, signal and text (the URL can preset them). */
export default function AdminRequestsPage() {
  return (
    <Suspense>
      <RequestsView />
    </Suspense>
  );
}
