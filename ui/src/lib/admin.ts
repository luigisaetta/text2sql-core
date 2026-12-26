// The figures of the console pages, as the agent server returns them (GET /admin/...).
"use client";
import { useCallback, useEffect, useState } from "react";
import type { ActivityRequest } from "./activity";

export interface Signal {
  code: string;
  weight: number;
  text: string;
}

export interface AdminRequest extends ActivityRequest {
  signals: Signal[];
  score: number;
  problem: boolean;
}

/** Where the requests of a console page come from. */
export interface Source {
  kind: "db" | "memory"; // the store DB ([agent.admin] enabled) or the memory of the server
  days: number; // the period read, cut at the retention for the DB
  since: string | null; // the start of the server, for the memory
  limit: number | null; // the requests kept in memory
}

export interface Overview {
  days: number;
  source: Source;
  totals: {
    requests: number;
    problems: number;
    problem_pct: number;
    thumbs_up: number;
    thumbs_down: number;
    queries: number;
    avg_tokens: number;
    avg_elapsed_s: number;
    running: number;
  };
  signals: (Signal & { count: number })[];
  by_day: DayRow[]; // the oldest day first
}

export interface DayRow {
  day: string;
  requests: number;
  problems: number;
  thumbs_down: number;
}

export interface TableRow {
  name: string;
  requests: number;
  in_prompt: number;
  used: number;
  used_pct: number;
  in_problems: number;
  problem_pct: number;
  thumbs_down: number;
}

/** Read one admin view for a number of days; reload() reads it again. */
export function useAdminView<T>(view: string, params: Record<string, string | number>) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState("");
  const query = new URLSearchParams(Object.entries(params).map(([key, value]) => [key, String(value)])).toString();

  const reload = useCallback(async () => {
    try {
      const response = await fetch(`/api/admin/${view}?${query}`);
      // an internal error of the agent server comes as plain text, not as JSON
      const text = await response.text();
      let body: { detail?: string } | null = null;
      try {
        body = JSON.parse(text);
      } catch {
        body = null;
      }
      if (!response.ok || body === null) {
        throw new Error(body?.detail ?? `the agent server answered ${response.status}: ${text.slice(0, 80)}`);
      }
      setData(body as T);
      setError("");
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : String(failure));
    }
  }, [view, query]);

  useEffect(() => {
    const first = setTimeout(reload, 0);
    return () => clearTimeout(first);
  }, [reload]);

  return { data, error, reload };
}

export interface SettingItem {
  key: string;
  value: string | number | boolean | null;
  needs: string; // what a change needs besides a restart; empty = only the restart
}

export interface SettingSection {
  name: string; // the section of config.toml, e.g. "retrieval"
  title: string;
  description: string;
  items: SettingItem[];
}

export interface SettingsView {
  version: string;
  schema_owner: string;
  sql_model: string;
  agent_model: string;
  embedding_model: string;
  index: { tables?: number; examples?: number; last_indexed?: string | null; error?: string };
  running: { admin: boolean; voice: boolean; telemetry: boolean };
  sections: SettingSection[];
}
