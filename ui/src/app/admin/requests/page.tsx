"use client";
import { useSearchParams } from "next/navigation";
import { Fragment, Suspense, useState } from "react";
import { AdminShell, DAY_CHOICES } from "@/components/AdminShell";
import { RequestDetail } from "@/components/RequestDetail";
import { type AdminRequest, type Overview, useAdminView } from "@/lib/admin";

const time = (iso: string) =>
  new Date(iso).toLocaleString([], { month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit" });

/** The signals of a request as badges: the text says it, the score orders them. */
function SignalBadges({ request }: { request: AdminRequest }) {
  return (
    <div className="flex flex-wrap gap-1">
      {request.signals.map((signal) => (
        <span
          key={signal.code}
          title={signal.text}
          className={`rounded-full px-2 py-0.5 text-[11px] font-medium ring-1 ${
            signal.weight >= 4 ? "bg-rose-50 text-rose-700 ring-rose-200" : "bg-amber-50 text-amber-800 ring-amber-200"
          }`}
        >
          {signal.code.replaceAll("_", " ")}
        </span>
      ))}
    </div>
  );
}

function RequestsView() {
  const params = useSearchParams();
  const fromUrl = Number(params.get("days"));
  const [days, setDays] = useState(DAY_CHOICES.includes(fromUrl) ? fromUrl : 7);
  const [signal, setSignal] = useState(params.get("signal") ?? "");
  const [text, setText] = useState("");
  const [query, setQuery] = useState("");
  const [open, setOpen] = useState<string | null>(null);
  const { data, error, reload } = useAdminView<{ requests: AdminRequest[] }>("requests", { days, signal, q: query });
  const signals = useAdminView<Overview>("overview", { days }).data?.signals ?? [];
  const requests = data?.requests ?? [];

  return (
    <AdminShell
      title="Problem requests"
      description="The requests with a problem score of 2 or more, the worst first. Open one to see its queries, tables and answer."
      days={days}
      onDays={setDays}
      onRefresh={reload}
      error={error}
    >
      <div className="flex flex-wrap items-center gap-2">
        <select
          value={signal}
          onChange={(e) => setSignal(e.target.value)}
          aria-label="Signal"
          className="rounded-lg border border-slate-200 bg-surface px-3 py-1.5 text-sm text-slate-700"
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
            placeholder="Search the questions…"
            className="w-64 rounded-lg border border-slate-200 bg-surface px-3 py-1.5 text-sm outline-none focus:border-indigo-400"
          />
        </form>
      </div>
      <div className="overflow-hidden rounded-xl border border-slate-200 bg-surface shadow-sm">
        <table className="w-full text-left text-sm">
          <thead className="bg-slate-50 text-[11px] tracking-wider text-slate-500 uppercase">
            <tr>
              <th className="px-4 py-2 text-right font-semibold">Score</th>
              <th className="px-4 py-2 font-semibold">Time</th>
              <th className="px-4 py-2 font-semibold">Question</th>
              <th className="px-4 py-2 font-semibold">Signals</th>
            </tr>
          </thead>
          <tbody>
            {data && requests.length === 0 && (
              <tr>
                <td colSpan={4} className="px-4 py-6 text-center text-sm text-slate-400">
                  No problem request in the period.
                </td>
              </tr>
            )}
            {requests.map((request) => (
              <Fragment key={request.id}>
                <tr
                  onClick={() => setOpen(open === request.id ? null : request.id)}
                  className="cursor-pointer border-t border-slate-100 align-top hover:bg-indigo-50/40"
                >
                  <td className="px-4 py-2.5 text-right font-semibold tabular-nums">{request.score}</td>
                  <td className="px-4 py-2.5 whitespace-nowrap text-slate-500 tabular-nums">{time(request.started_at)}</td>
                  <td className="max-w-md px-4 py-2.5">
                    <span className="mr-1 inline-block text-slate-400">{open === request.id ? "▾" : "▸"}</span>
                    {request.question}
                  </td>
                  <td className="px-4 py-2.5">
                    <SignalBadges request={request} />
                  </td>
                </tr>
                {open === request.id && (
                  <tr className="border-t border-slate-100">
                    <td colSpan={4}>
                      <ul className="space-y-0.5 bg-slate-50 px-4 pt-3 text-xs text-slate-600">
                        {request.signals.map((item) => (
                          <li key={item.code}>
                            +{item.weight} · {item.text}
                          </li>
                        ))}
                      </ul>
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

/** The problem requests, with filters by signal and by text (the URL can preset them). */
export default function AdminRequestsPage() {
  return (
    <Suspense>
      <RequestsView />
    </Suspense>
  );
}
