// One request of the agent as the server records it (activity.RequestRecord), shown in the console.

export interface ActivityTokens {
  calls: number;
  input_tokens: number;
  output_tokens: number;
  reasoning_tokens: number;
}

export interface ActivityQuery {
  question: string; // as the agent wrote it for generate_sql
  valid: boolean;
  sql: string | null;
  tables: string[];
  attempts: number; // more than 1: corrected after an EXPLAIN PLAN error
  error: string | null;
  generate_s: number;
  tokens: ActivityTokens;
  query_id: string | null;
  executed: boolean;
  row_count: number | null;
  truncated: boolean;
  execute_s: number | null;
  execute_error: string | null;
  search_score?: number | null; // best search score of the tables of the prompt
}

export interface ActivityRequest {
  id: string;
  question: string;
  started_at: string; // ISO, UTC
  thread_id: string | null;
  status: "running" | "done" | "error";
  elapsed_s: number | null;
  answer: string;
  agent_tokens: ActivityTokens;
  sql_tokens: ActivityTokens;
  queries: ActivityQuery[];
  charts: number;
  described: boolean;
  tool_errors: string[];
  requeried: boolean; // the agent generated more than one query
  corrected: boolean; // a query needed more than one attempt
  no_tools: boolean; // answered without tools
  feedback?: number | null; // 1 thumbs up, -1 thumbs down
  feedback_note?: string;
}

/** Input plus output tokens of the agent and of text2sql-core. */
export function totalTokens(request: ActivityRequest): number {
  const { agent_tokens: agent, sql_tokens: sql } = request;
  return agent.input_tokens + agent.output_tokens + sql.input_tokens + sql.output_tokens;
}
