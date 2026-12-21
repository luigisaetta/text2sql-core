// Reads the SSE stream of the agent and turns each event into a change of the turn.
import {
  addTokens,
  currentQuery,
  type ChartSpec,
  type ChartStep,
  type ChartType,
  type DescribeStep,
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

/** Replace the last describe step of the turn with the result of change. */
function updateDescribe(turn: Turn, change: (step: DescribeStep) => DescribeStep): Turn {
  const index = turn.steps.findLastIndex((step) => step.kind === "describe");
  if (index < 0) return turn;
  const steps = [...turn.steps];
  const step = steps[index];
  if (step.kind === "describe") steps[index] = { kind: "describe", describe: change(step.describe) };
  return { ...turn, steps };
}

/** Replace the last chart of the turn with the result of change. */
function updateChart(turn: Turn, change: (chart: ChartStep) => ChartStep): Turn {
  if (turn.charts.length === 0) return turn;
  const charts = [...turn.charts];
  charts[charts.length - 1] = change(charts[charts.length - 1]);
  return { ...turn, charts };
}

/** The chart in a make_chart result. */
function chartSpec(result: Record<string, unknown>): ChartSpec {
  return {
    queryId: String(result.query_id ?? ""),
    chart: result.chart as ChartType,
    x: String(result.x ?? ""),
    y: (result.y as string[]) ?? [],
    series: (result.series as string | null) ?? null,
    title: String(result.title ?? ""),
    truncated: result.truncated === true,
  };
}

/** The tokens text2sql-core reports in a tool result. */
function toolTokens(result: Record<string, unknown> | null): Tokens {
  const usage = (result?.usage ?? {}) as Record<string, unknown>;
  return {
    input: num(usage.input_tokens),
    output: num(usage.output_tokens),
    reasoning: num(usage.reasoning_tokens),
    calls: num(usage.calls),
  };
}

/** Apply one event of the stream to the turn; returns the new turn. */
export function applyEvent(turn: Turn, event: AgentEvent): Turn {
  switch (event.type) {
    case "tool_start": {
      const args = (event.arguments ?? {}) as Record<string, unknown>;
      if (event.tool === "describe_tables") {
        const describe: DescribeStep = {
          status: "running",
          topic: String(args.topic ?? "") || undefined,
          requested: String(args.tables ?? "") || undefined,
        };
        return { ...turn, steps: [...turn.steps, { kind: "describe", describe }] };
      }
      if (event.tool === "make_chart") {
        const chart: ChartStep = { status: "running", requested: String(args.chart ?? "") || undefined };
        const index = turn.charts.length;
        return {
          ...turn,
          charts: [...turn.charts, chart],
          steps: [...turn.steps, { kind: "chart", chart: index }],
        };
      }
      if (event.tool === "generate_sql") {
        // a new query: the earlier ones stay in the turn
        const query: Query = {
          sqlStep: { status: "running", question: String(args.question ?? "") },
          execStep: { status: "pending" },
        };
        const index = turn.queries.length;
        return {
          ...turn,
          queries: [...turn.queries, query],
          steps: [...turn.steps, { kind: "generate", query: index }],
          answer: "",
        };
      }
      if (event.tool === "execute_sql") {
        const updated = updateQuery(turn, (query) => ({ ...query, execStep: { status: "running" } }));
        const index = turn.queries.length - 1;
        return { ...updated, steps: [...updated.steps, { kind: "execute", query: index }] };
      }
      return turn;
    }
    case "tool_complete":
      return applyToolResult(turn, event);
    case "custom": {
      // the id of the request on the agent server (ActivityHook), for the feedback
      if (event.name === "request") {
        const id = (event.data as { id?: unknown } | undefined)?.id;
        return typeof id === "string" ? { ...turn, requestId: id } : turn;
      }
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

/** Attach the rows read from GET /queries/{id} to a chart of the turn. */
export function attachChartRows(turn: Turn, index: number, rows: Rows): Turn {
  const charts = turn.charts.map((chart, i) => (i === index ? { ...chart, rows } : chart));
  return { ...turn, charts };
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
  if (event.tool === "describe_tables") {
    const tables = (result?.tables ?? []) as { name: string }[];
    const updated = updateDescribe(turn, (step) => ({
      ...step,
      status: error ? "failed" : "done",
      error,
      scope: (result?.scope as string) ?? undefined,
      tables: tables.map((table) => table.name),
      missing: (result?.missing as string[]) ?? [],
    }));
    return { ...updated, sqlTokens: addTokens(turn.sqlTokens, toolTokens(result)) };
  }
  if (event.tool === "make_chart") {
    return updateChart(turn, (chart) =>
      error || !result
        ? { ...chart, status: "failed", error: error ?? "no chart" }
        : { ...chart, status: "done", spec: chartSpec(result) },
    );
  }
  if (event.tool === "generate_sql") {
    const tokens = toolTokens(result);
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
  const steps = turn.steps.map((step) =>
    step.kind === "describe"
      ? { ...step, describe: { ...step.describe, status: close(step.describe.status) } }
      : step,
  );
  const charts = turn.charts.map((chart) => ({ ...chart, status: close(chart.status) }));
  return {
    ...turn,
    queries,
    charts,
    steps,
    finished: true,
    answering: false,
    elapsedMs: Date.now() - turn.startedAt,
  };
}
