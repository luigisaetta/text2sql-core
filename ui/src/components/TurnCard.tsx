"use client";
import { guessLanguage } from "@/lib/language";
import { currentActivity } from "@/lib/progress";
import type { Query, Turn } from "@/lib/types";
import { Answer } from "./Answer";
import { ChartCard, type DrillActions } from "./ChartCard";
import { FeedbackBar } from "./FeedbackBar";
import { Spinner } from "./icons";
import { ResultTable } from "./ResultTable";
import { TokenBar } from "./TokenBar";

function rowsLabel(query: Query) {
  const count = query.execStep.rowCount ?? query.rows?.rows.length ?? 0;
  return `${count.toLocaleString()} ${count === 1 ? "row" : "rows"}`;
}

/** The rows of an earlier query of the turn: collapsed, with the question it answered. */
function EarlierResult({ query, index }: { query: Query; index: number }) {
  return (
    <details className="group rounded-xl border border-dashed border-slate-300 bg-slate-50/60 px-3 py-2">
      <summary className="cursor-pointer list-none text-xs text-slate-500 select-none">
        <span className="mr-1 inline-block transition group-open:rotate-90">▸</span>
        Query {index}
        {query.sqlStep.question && <> · “{query.sqlStep.question}”</>} · {rowsLabel(query)}
      </summary>
      <div className="mt-2">{query.rows && <ResultTable data={query.rows} />}</div>
    </details>
  );
}

/** One exchange of the conversation: the question, the answer and the data behind it. */
export function TurnCard({
  turn,
  drill,
  feedback = false,
}: {
  turn: Turn;
  drill?: Omit<DrillActions, "language">;
  feedback?: boolean; // show the thumbs up and down (the agent records its requests)
}) {
  const withRows = turn.queries
    .map((query, i) => ({ query, index: i + 1 }))
    .filter(({ query }) => query.rows);
  const last = withRows.at(-1);
  const earlier = withRows.slice(0, -1);
  return (
    <article className="space-y-3">
      <div className="flex justify-end">
        <p className="max-w-[80%] rounded-2xl rounded-br-md bg-indigo-600 px-4 py-2.5 text-[15px] whitespace-pre-wrap text-white shadow-sm">
          {turn.question}
        </p>
      </div>
      <div className="space-y-4 rounded-2xl border border-slate-200 bg-surface p-5 shadow-sm">
        {!turn.finished && !turn.answer && (
          <p className="flex items-center gap-2 text-sm text-indigo-600 dark:text-indigo-400">
            <Spinner /> {currentActivity(turn)}
          </p>
        )}
        {turn.answer && <Answer text={turn.answer} streaming={!turn.finished} />}
        {turn.error && (
          <p className="rounded-lg bg-rose-50 px-3 py-2 text-sm text-rose-700 ring-1 ring-rose-200">{turn.error}</p>
        )}
        {turn.charts.map((chart, i) => (
          <ChartCard key={i} chart={chart} drill={drill && { ...drill, language: guessLanguage(turn.question) }} />
        ))}
        {earlier.map(({ query, index }) => (
          <EarlierResult key={index} query={query} index={index} />
        ))}
        {last?.query.rows && (
          <div className="space-y-1.5">
            {withRows.length > 1 && (
              <p className="text-xs text-slate-500">
                Query {last.index} · {rowsLabel(last.query)}
              </p>
            )}
            <ResultTable data={last.query.rows} />
          </div>
        )}
        {turn.finished && <TokenBar sql={turn.sqlTokens} agent={turn.agentTokens} elapsedMs={turn.elapsedMs} />}
        {feedback && turn.finished && !turn.error && turn.requestId && <FeedbackBar requestId={turn.requestId} />}
      </div>
    </article>
  );
}
