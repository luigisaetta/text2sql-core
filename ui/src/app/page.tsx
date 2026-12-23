"use client";
import { useEffect, useRef, useState } from "react";
import { ActivityPanel } from "@/components/ActivityPanel";
import { ChartBars, Cog, Database, Send, Stop } from "@/components/icons";
import { ThemeButton } from "@/components/ThemeButton";
import { TurnCard } from "@/components/TurnCard";
import { VoiceButton } from "@/components/VoiceButton";
import { SAMPLE_QUESTIONS } from "@/lib/samples";
import { applyEvent, attachChartRows, attachRows, readEvents } from "@/lib/stream";
import { addTokens, newTurn, NO_TOKENS, type AgentInfo, type Rows, type Turn } from "@/lib/types";

export default function Home() {
  const [turns, setTurns] = useState<Turn[]>([]);
  const [input, setInput] = useState("");
  const [busy, setBusy] = useState(false);
  const [info, setInfo] = useState<AgentInfo | null>(null);
  const [offline, setOffline] = useState(false);
  // the error of the last voice question (experimental), shown above the question box
  const [voiceError, setVoiceError] = useState("");
  const questionBox = useRef<HTMLTextAreaElement>(null);
  // one conversation of the agent; created at the first question, not during the prerender
  const threadId = useRef("");
  const abort = useRef<AbortController | null>(null);
  const bottom = useRef<HTMLDivElement>(null);

  useEffect(() => {
    fetch("/api/info")
      .then((r) => (r.ok ? r.json() : Promise.reject()))
      .then(setInfo)
      .catch(() => setOffline(true));
  }, []);

  useEffect(() => {
    bottom.current?.scrollIntoView({ behavior: "smooth", block: "end" });
  }, [turns]);

  const update = (id: string, change: (turn: Turn) => Turn) =>
    setTurns((all) => all.map((turn) => (turn.id === id ? change(turn) : turn)));

  const fetchRows = async (queryId: string): Promise<Rows | null> => {
    const response = await fetch(`/api/queries/${queryId}`);
    if (!response.ok) return null;
    const data = await response.json();
    return { columns: data.columns, rows: data.rows, truncated: data.truncated };
  };

  const loadRows = async (id: string, queryId: string) => {
    const rows = await fetchRows(queryId);
    if (rows) update(id, (turn) => attachRows(turn, queryId, rows));
  };

  // a chart may draw the rows of a query of an earlier turn: they are read again
  const loadChartRows = async (id: string, index: number, queryId: string) => {
    const rows = await fetchRows(queryId);
    if (rows) update(id, (turn) => attachChartRows(turn, index, rows));
  };

  const ask = async (question: string) => {
    question = question.trim();
    if (!question || busy) return;
    if (!threadId.current) threadId.current = crypto.randomUUID();
    const turn = newTurn(question);
    setTurns((all) => [...all, turn]);
    setInput("");
    setBusy(true);
    const controller = new AbortController();
    abort.current = controller;
    try {
      const response = await fetch("/api/stream", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ prompt: question, thread_id: threadId.current }),
        signal: controller.signal,
      });
      if (!response.ok || !response.body) {
        const detail = await response.text();
        throw new Error(detail || `HTTP ${response.status}`);
      }
      let charts = 0;
      for await (const event of readEvents(response)) {
        update(turn.id, (current) => applyEvent(current, event));
        if (event.type === "tool_start" && event.tool === "make_chart") charts += 1;
        if (event.type !== "tool_complete" || event.error) continue;
        const result = typeof event.result === "string" ? JSON.parse(event.result) : event.result;
        if (!result?.query_id) continue;
        if (event.tool === "execute_sql") void loadRows(turn.id, result.query_id);
        if (event.tool === "make_chart") void loadChartRows(turn.id, charts - 1, result.query_id);
      }
      update(turn.id, (current) => (current.finished ? current : applyEvent(current, { type: "done" })));
    } catch (error) {
      const message = controller.signal.aborted ? "Stopped." : error instanceof Error ? error.message : String(error);
      update(turn.id, (current) => applyEvent(current, { type: "error", message }));
    } finally {
      setBusy(false);
      abort.current = null;
    }
  };

  // a click on a chart: ask the drill-down question now, or put it in the box to edit
  const drill = {
    busy,
    onAsk: (question: string) => void ask(question),
    onEdit: (question: string) => {
      setInput(question);
      questionBox.current?.focus();
    },
  };

  const reset = () => {
    abort.current?.abort();
    setTurns([]);
    threadId.current = "";
  };

  const session = turns.reduce(
    (sum, turn) => addTokens(sum, addTokens(turn.sqlTokens, turn.agentTokens)),
    NO_TOKENS,
  );

  return (
    <div className="flex h-screen bg-slate-50 text-slate-900">
      <aside className="hidden w-[340px] shrink-0 lg:w-[400px] flex-col border-r border-slate-200 bg-slate-100/70 md:flex">
        <div className="flex items-center gap-2.5 border-b border-slate-200 bg-surface px-5 py-4">
          <span className="flex h-9 w-9 items-center justify-center rounded-xl bg-indigo-600 text-white shadow-sm">
            <Database />
          </span>
          <div className="min-w-0">
            <p className="text-sm font-semibold">text2sql agent</p>
            {offline ? (
              <p className="text-xs text-rose-600 dark:text-rose-400">Agent server not reachable</p>
            ) : (
              info && (
                <p className="truncate text-xs text-slate-400" title={`Agent ${info.agent_model} · SQL ${info.sql_model}`}>
                  <span className="font-mono text-slate-600">{info.schema_owner}</span> · {info.agent_model}
                </p>
              )
            )}
          </div>
          <ThemeButton className="ml-auto shrink-0" />
        </div>
        <p className="px-5 pt-4 pb-2 text-[11px] font-semibold tracking-wider text-slate-400 uppercase">
          Activity and SQL
        </p>
        <div className="flex-1 overflow-y-auto px-3 pb-3">
          <ActivityPanel turns={turns} />
        </div>
        <div className="space-y-3 border-t border-slate-200 bg-surface px-5 py-4">
          <div className="text-xs text-slate-500">
            <p className="mb-1 font-semibold text-slate-600">Session tokens</p>
            <p>{(session.input + session.output).toLocaleString()} total · {session.calls} LLM calls</p>
            <p className="text-slate-400">
              {session.input.toLocaleString()} in · {session.output.toLocaleString()} out
              {session.reasoning > 0 && <> · {session.reasoning.toLocaleString()} reasoning</>}
            </p>
          </div>
          <button onClick={reset} className="w-full rounded-lg border border-slate-200 px-3 py-2 text-sm font-medium text-slate-700 hover:bg-slate-50">
            New conversation
          </button>
          {info?.activity && (
            // a new tab: the conversation of this page is kept in its memory only
            <a
              href="/activity"
              target="_blank"
              rel="noopener"
              className="block w-full rounded-lg px-3 py-1.5 text-center text-xs font-medium text-indigo-600 dark:text-indigo-400 hover:bg-indigo-50"
            >
              Activity: requests, queries and tokens ↗
            </a>
          )}
          {info && (
            // the admin pages open in a new tab, like the Activity page: statistics, then settings
            <nav aria-label="Admin" className="grid grid-cols-2 gap-2">
              {info.admin && (
                <a
                  href="/admin"
                  target="_blank"
                  rel="noopener"
                  className="flex items-center justify-center gap-1.5 rounded-lg border border-slate-200 px-3 py-1.5 text-xs font-medium text-slate-600 hover:bg-slate-50 hover:text-slate-900"
                >
                  <ChartBars className="h-3.5 w-3.5 text-indigo-600" /> Statistics ↗
                </a>
              )}
              <a
                href="/admin/settings"
                target="_blank"
                rel="noopener"
                className={`flex items-center justify-center gap-1.5 rounded-lg border border-slate-200 px-3 py-1.5 text-xs font-medium text-slate-600 hover:bg-slate-50 hover:text-slate-900 ${info.admin ? "" : "col-span-2"}`}
              >
                <Cog className="h-3.5 w-3.5 text-indigo-600" /> Settings ↗
              </a>
            </nav>
          )}
        </div>
      </aside>

      <main className="flex min-w-0 flex-1 flex-col">
        <div className="flex-1 overflow-y-auto">
          <div className="mx-auto max-w-4xl space-y-8 px-4 py-8 sm:px-8">
            {turns.length === 0 && (
              <div className="pt-20 text-center">
                <span className="mx-auto mb-4 flex h-12 w-12 items-center justify-center rounded-2xl bg-indigo-600 text-white shadow-md">
                  <Database className="h-6 w-6" />
                </span>
                <h1 className="text-2xl font-semibold tracking-tight">What do you want to know?</h1>
                <p className="mt-2 text-sm text-slate-500">
                  Ask about the data, or about which data there is. The agent reads the schema, writes
                  the SQL, runs it with a read-only user and explains the result.
                </p>
                <div className="mx-auto mt-8 flex max-w-2xl flex-wrap justify-center gap-2">
                  {SAMPLE_QUESTIONS.map((question) => (
                    <button
                      key={question}
                      onClick={() => ask(question)}
                      disabled={busy}
                      className="rounded-full border border-slate-200 bg-surface px-3.5 py-1.5 text-[13px] text-slate-600 shadow-sm hover:border-indigo-300 hover:text-indigo-700 disabled:opacity-50"
                    >
                      {question}
                    </button>
                  ))}
                </div>
              </div>
            )}
            {turns.map((turn) => (
              <TurnCard key={turn.id} turn={turn} drill={drill} feedback={info?.activity} />
            ))}
            <div ref={bottom} />
          </div>
        </div>
        <form
          onSubmit={(e) => {
            e.preventDefault();
            ask(input);
          }}
          className="border-t border-slate-200 bg-surface/80 px-4 py-4 backdrop-blur sm:px-8"
        >
          {voiceError && (
            <p className="mx-auto mb-2 flex max-w-4xl items-center gap-3 rounded-xl border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-700">
              {voiceError}
              <button type="button" onClick={() => setVoiceError("")} className="ml-auto rounded-md px-2 py-0.5 hover:bg-rose-100">
                Close
              </button>
            </p>
          )}
          <div className="mx-auto flex max-w-4xl items-end gap-2 rounded-2xl border border-slate-300 bg-surface p-2 shadow-sm focus-within:border-indigo-400 focus-within:ring-4 focus-within:ring-indigo-100">
            <textarea
              ref={questionBox}
              value={input}
              onChange={(e) => setInput(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter" && !e.shiftKey) {
                  e.preventDefault();
                  ask(input);
                }
              }}
              rows={1}
              placeholder="Ask a question about the data…"
              className="max-h-40 min-h-[40px] flex-1 resize-none bg-transparent px-2 py-2 text-[15px] outline-none placeholder:text-slate-400"
            />
            {info?.voice && (
              <VoiceButton
                disabled={busy}
                maxSeconds={info.voice_max_seconds ?? 30}
                onText={(text) => {
                  // the text goes in the box, to check and edit before sending
                  setVoiceError("");
                  setInput((current) => (current.trim() ? `${current.trimEnd()} ${text}` : text));
                  questionBox.current?.focus();
                }}
                onError={setVoiceError}
              />
            )}
            {busy ? (
              <button type="button" onClick={() => abort.current?.abort()} className="flex h-10 w-10 items-center justify-center rounded-xl bg-slate-800 text-white hover:bg-slate-700" aria-label="Stop">
                <Stop />
              </button>
            ) : (
              <button type="submit" disabled={!input.trim()} className="flex h-10 w-10 items-center justify-center rounded-xl bg-indigo-600 text-white hover:bg-indigo-500 disabled:bg-slate-200 disabled:text-slate-400" aria-label="Send">
                <Send />
              </button>
            )}
          </div>
          <p className="mx-auto mt-2 max-w-4xl text-center text-[11px] text-slate-400">
            Enter to send · Shift+Enter for a new line · results are checked by nobody: verify before use
          </p>
        </form>
      </main>
    </div>
  );
}
