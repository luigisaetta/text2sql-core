// The progress messages of a turn, shared by the activity panel and the conversation.
import type { StepStatus, Step, Turn } from "./types";

const DESCRIBE: Record<StepStatus, string> = {
  pending: "Look at the schema",
  running: "Looking at the schema…",
  done: "Schema read",
  failed: "Schema not read",
  skipped: "Schema not read",
};

const GENERATE: Record<StepStatus, string> = {
  pending: "Generate the SQL",
  running: "Generating the SQL…",
  done: "SQL generated and validated",
  failed: "No valid SQL",
  skipped: "SQL not generated",
};

const EXECUTE: Record<StepStatus, string> = {
  pending: "Run the query",
  running: "Running the query…",
  done: "Query executed",
  failed: "Query failed",
  skipped: "Query not run",
};

const CHART: Record<StepStatus, string> = {
  pending: "Draw the chart",
  running: "Preparing the chart…",
  done: "Chart ready",
  failed: "Chart not drawn",
  skipped: "Chart not drawn",
};

/** The status of one step of the turn. */
export function stepStatus(turn: Turn, step: Step): StepStatus {
  if (step.kind === "describe") return step.describe.status;
  if (step.kind === "chart") return turn.charts[step.chart].status;
  const query = turn.queries[step.query];
  return step.kind === "generate" ? query.sqlStep.status : query.execStep.status;
}

/** The title of one step, for its status; numbered when the turn has several queries. */
export function stepTitle(turn: Turn, step: Step): string {
  const status = stepStatus(turn, step);
  if (step.kind === "describe") return DESCRIBE[status];
  if (step.kind === "chart") return CHART[status];
  const title = (step.kind === "generate" ? GENERATE : EXECUTE)[status];
  return turn.queries.length > 1 ? `${title} (query ${step.query + 1})` : title;
}

/** The status of the agent model itself: thinking between the tools, then the answer. */
export function answerStatus(turn: Turn): StepStatus {
  if (turn.finished) return turn.error ? "failed" : "done";
  const busy = turn.steps.some((step) => stepStatus(turn, step) === "running");
  return busy ? "pending" : "running";
}

/** The title of the answer step. */
export function answerTitle(turn: Turn): string {
  const status = answerStatus(turn);
  if (status === "done") return "Answered";
  if (status === "failed") return "Stopped";
  return turn.steps.length === 0 ? "Thinking…" : "Reading the result…";
}

/** What the agent is doing now, in one line (for the conversation). */
export function currentActivity(turn: Turn): string {
  const running = turn.steps.findLast((step) => stepStatus(turn, step) === "running");
  return running ? stepTitle(turn, running) : answerTitle(turn);
}
