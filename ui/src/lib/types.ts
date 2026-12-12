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

export interface Turn {
  id: string;
  question: string;
  sqlStep: SqlStep;
  execStep: ExecStep;
  answer: string;
  answering: boolean;
  finished: boolean;
  error?: string;
  rows?: Rows;
  sqlTokens: Tokens; // text2sql-core: rerank and SQL generation
  agentTokens: Tokens; // the agent LLM
  startedAt: number;
  elapsedMs?: number;
}

export interface AgentInfo {
  agent_model: string;
  sql_model: string;
  schema_owner: string;
  max_rows: number;
}

export function newTurn(question: string): Turn {
  return {
    id: crypto.randomUUID(),
    question,
    sqlStep: { status: "pending" },
    execStep: { status: "pending" },
    answer: "",
    answering: false,
    finished: false,
    sqlTokens: NO_TOKENS,
    agentTokens: NO_TOKENS,
    startedAt: Date.now(),
  };
}
