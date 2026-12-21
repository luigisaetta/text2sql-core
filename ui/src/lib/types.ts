// Shapes of the data shown by the UI.

export type StepStatus = "pending" | "running" | "done" | "failed" | "skipped";

export interface Tokens {
  input: number;
  output: number;
  reasoning: number;
  calls: number;
}

export const NO_TOKENS: Tokens = { input: 0, output: 0, reasoning: 0, calls: 0 };

export function addTokens(a: Tokens, b: Tokens): Tokens {
  return {
    input: a.input + b.input,
    output: a.output + b.output,
    reasoning: a.reasoning + b.reasoning,
    calls: a.calls + b.calls,
  };
}

export interface SqlStep {
  status: StepStatus;
  question?: string; // the question as the agent passed it to generate_sql
  sql?: string;
  tables?: string[];
  attempts?: number;
  elapsedS?: number;
  error?: string;
  queryId?: string;
}

export interface ExecStep {
  status: StepStatus;
  rowCount?: number;
  truncated?: boolean;
  elapsedS?: number;
  error?: string;
}

export interface Rows {
  columns: string[];
  rows: unknown[][];
  truncated: boolean;
}

/** One query of a turn: the agent may write a second one after reading the first result. */
export interface Query {
  sqlStep: SqlStep;
  execStep: ExecStep;
  rows?: Rows;
}

export const NO_QUERY: Query = { sqlStep: { status: "pending" }, execStep: { status: "pending" } };

/** A look at the schema index (describe_tables): no data is read. */
export interface DescribeStep {
  status: StepStatus;
  topic?: string; // what the agent asked about
  requested?: string; // table names the agent asked for, comma-separated
  scope?: string; // all | topic | names
  tables?: string[]; // the tables described
  missing?: string[];
  error?: string;
}

export type ChartType = "bar" | "stacked_bar" | "line" | "area" | "scatter" | "donut";

/** A chart as checked by make_chart: columns of the rows of an executed query. */
export interface ChartSpec {
  queryId: string;
  chart: ChartType;
  x: string;
  y: string[];
  series: string | null;
  title: string;
  truncated: boolean;
}

/** A chart the agent asked for; its rows come from GET /queries/{id}. */
export interface ChartStep {
  status: StepStatus;
  requested?: string; // the chart type the agent asked for
  spec?: ChartSpec;
  rows?: Rows;
  error?: string;
}

/** One action of the agent, in order: the indexes point at turn.queries or turn.charts. */
export type Step =
  | { kind: "describe"; describe: DescribeStep }
  | { kind: "generate"; query: number }
  | { kind: "execute"; query: number }
  | { kind: "chart"; chart: number };

export interface Turn {
  id: string;
  question: string;
  queries: Query[]; // in order of generation
  charts: ChartStep[]; // in order of request
  steps: Step[]; // every action of the agent, in order (shown in the activity panel)
  answer: string;
  answering: boolean;
  finished: boolean;
  error?: string;
  sqlTokens: Tokens; // text2sql-core: schema retrieval, rerank and SQL generation
  agentTokens: Tokens; // the agent LLM
  startedAt: number;
  elapsedMs?: number;
  requestId?: string; // id of the request on the agent server, for the feedback
}

export interface AgentInfo {
  agent_model: string;
  sql_model: string;
  schema_owner: string;
  max_rows: number;
  voice?: boolean; // voice questions available (experimental, macOS only)
  voice_max_seconds?: number;
  activity?: boolean; // the agent records its requests for the Activity page
  admin?: boolean; // the requests are saved for the admin pages
}

export function newTurn(question: string): Turn {
  return {
    id: crypto.randomUUID(),
    question,
    queries: [],
    charts: [],
    steps: [],
    answer: "",
    answering: false,
    finished: false,
    sqlTokens: NO_TOKENS,
    agentTokens: NO_TOKENS,
    startedAt: Date.now(),
  };
}

/** The query the turn is working on (or the last one), or an empty one. */
export function currentQuery(turn: Turn): Query {
  return turn.queries.at(-1) ?? NO_QUERY;
}
