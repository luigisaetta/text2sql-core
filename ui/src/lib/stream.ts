// Reads the SSE stream of the agent and turns each event into a change of the turn.
import {
  addTokens,
  currentQuery,
  type Query,
  type Rows,
  type StepStatus,
  type Tokens,
  type Turn,
} from "./types";

type AgentEvent = Record<string, unknown> & { type: string };

/** Read "data: {json}" frames from a fetch response until "data: [DONE]". */
export async function* readEvents(response: Response): AsyncGenerator<AgentEvent> {
  const reader = response.body!.pipeThrough(new TextDecoderStream()).getReader();
  let buffer = "";
  while (true) {
    const { value, done } = await reader.read();
    if (done) return;
    buffer += value;
    let end: number;
    while ((end = buffer.indexOf("\n\n")) >= 0) {
      const frame = buffer.slice(0, end);
      buffer = buffer.slice(end + 2);
      const data = frame
        .split("\n")
        .filter((line) => line.startsWith("data:"))
        .map((line) => line.slice(5).trimStart())
        .join("\n");
      if (!data) continue;
      if (data === "[DONE]") return;
      try {
        yield JSON.parse(data) as AgentEvent;
      } catch {
        // a frame that is not JSON is ignored
      }
    }
  }
}

/** The tool result is the JSON text the tool returned. */
function parseResult(result: unknown): Record<string, unknown> | null {
  if (typeof result !== "string") return (result as Record<string, unknown>) ?? null;
  try {
    return JSON.parse(result);
  } catch {
    return null;
  }
}

function num(value: unknown): number {
  return typeof value === "number" ? value : 0;
}

/** Token usage of one call of the agent model. */
function modelTokens(usage: Record<string, unknown>): Tokens {
  return {
    input: num(usage.input_tokens),
    output: num(usage.output_tokens),
    reasoning: num(usage.reasoning_tokens),
    calls: 1,
  };
}

/** Replace the last query of the turn with the result of change. */
function updateQuery(turn: Turn, change: (query: Query) => Query): Turn {
  const queries = [...turn.queries];
  queries[queries.length - 1] = change(currentQuery(turn));
  return { ...turn, queries };
}

/** Apply one event of the stream to the turn; returns the new turn. */
export function applyEvent(turn: Turn, event: AgentEvent): Turn {
  switch (event.type) {
    case "tool_start": {
      const args = (event.arguments ?? {}) as Record<string, unknown>;
      if (event.tool === "generate_sql") {
        // a new query: the earlier ones stay in the turn, shown as replaced
        const query: Query = {
          sqlStep: { status: "running", question: String(args.question ?? "") },
          execStep: { status: "pending" },
        };
        return { ...turn, queries: [...turn.queries, query], answer: "" };
      }
      if (event.tool === "execute_sql") {
        return updateQuery(turn, (query) => ({ ...query, execStep: { status: "running" } }));
      }
      return turn;
    }
    case "tool_complete":
      return applyToolResult(turn, event);
    case "custom": {
      // tokens of one call of the agent model (UsageHook of the agent server)
      if (event.name !== "model_usage") return turn;
      const tokens = modelTokens((event.data ?? {}) as Record<string, unknown>);
      return { ...turn, agentTokens: addTokens(turn.agentTokens, tokens) };
    }
    case "model_chunk": {
      if (!event.done && typeof event.content === "string" && event.content && !event.tool_calls) {
        return { ...turn, answer: turn.answer + event.content, answering: true };
      }
      return turn;
    }
    case "done": {
      const message = typeof event.message === "string" ? event.message : "";
      return finish({ ...turn, answer: message || turn.answer });
    }
    case "error":
      return finish({ ...turn, error: String(event.message ?? event.error ?? "agent error") });
    default:
      return turn;
  }
}

/** Attach the rows read from GET /queries/{id} to the query with that id. */
export function attachRows(turn: Turn, queryId: string, rows: Rows): Turn {
  const queries = turn.queries.map((query) =>
    query.sqlStep.queryId === queryId ? { ...query, rows } : query,
  );
  return { ...turn, queries };
}

function applyToolResult(turn: Turn, event: AgentEvent): Turn {
  const error = event.error ? String(event.error) : undefined;
  const result = parseResult(event.result);
  if (event.tool === "generate_sql") {
    const usage = (result?.usage ?? {}) as Record<string, unknown>;
    const tokens: Tokens = {
      input: num(usage.input_tokens),
      output: num(usage.output_tokens),
      reasoning: num(usage.reasoning_tokens),
      calls: num(usage.calls),
    };
    const valid = !error && result?.valid === true;
    const updated = updateQuery(turn, (query) => ({
      sqlStep: {
        ...query.sqlStep,
        status: valid ? "done" : "failed",
        sql: (result?.sql as string) ?? undefined,
        tables: (result?.tables as string[]) ?? [],
        attempts: num(result?.attempts),
        elapsedS: num(result?.elapsed_s),
        error: error ?? ((result?.error as string) || undefined),
        queryId: (result?.query_id as string) ?? undefined,
      },
      execStep: valid ? query.execStep : { status: "skipped" },
    }));
    return { ...updated, sqlTokens: addTokens(turn.sqlTokens, tokens) };
  }
  if (event.tool === "execute_sql") {
    return updateQuery(turn, (query) => ({
      ...query,
      execStep: error
        ? { status: "failed", error }
        : {
            status: "done",
            rowCount: num(result?.row_count),
            truncated: result?.truncated === true,
            elapsedS: num(result?.elapsed_s),
          },
    }));
  }
  return turn;
}

function finish(turn: Turn): Turn {
  const close = (status: StepStatus): StepStatus =>
    status === "pending" || status === "running" ? "skipped" : status;
  const queries = turn.queries.map((query) => ({
    ...query,
    sqlStep: { ...query.sqlStep, status: close(query.sqlStep.status) },
    execStep: { ...query.execStep, status: close(query.execStep.status) },
  }));
  return {
    ...turn,
    queries,
    finished: true,
    answering: false,
    elapsedMs: Date.now() - turn.startedAt,
  };
}
