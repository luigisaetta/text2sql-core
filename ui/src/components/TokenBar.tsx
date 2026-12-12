import type { Tokens } from "@/lib/types";

const k = (n: number) => (n >= 10000 ? `${(n / 1000).toFixed(1)}k` : n.toLocaleString());

/** Tokens of one part of a turn: input, output and (if any) reasoning. */
function Part({ label, tokens }: { label: string; tokens: Tokens }) {
  return (
    <span className="whitespace-nowrap">
      <span className="font-medium text-slate-600">{label}</span> {k(tokens.input)} in · {k(tokens.output)} out
      {tokens.reasoning > 0 && <> · {k(tokens.reasoning)} reasoning</>}
    </span>
  );
}

/** Token usage of a turn: the SQL generation (text2sql-core) and the agent LLM. */
export function TokenBar({ sql, agent, elapsedMs }: { sql: Tokens; agent: Tokens; elapsedMs?: number }) {
  const total = sql.input + sql.output + agent.input + agent.output;
  return (
    <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-[11.5px] text-slate-400">
      <Part label="SQL generation" tokens={sql} />
      <Part label="Agent" tokens={agent} />
      <span className="whitespace-nowrap">
        <span className="font-medium text-slate-600">Total</span> {k(total)} tokens
      </span>
      {elapsedMs !== undefined && <span className="whitespace-nowrap">{(elapsedMs / 1000).toFixed(1)} s</span>}
    </div>
  );
}
