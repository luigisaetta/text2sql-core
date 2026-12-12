"use client";
import { useState } from "react";

const KEYWORDS =
  /\b(SELECT|FROM|WHERE|JOIN|LEFT|RIGHT|FULL|OUTER|INNER|ON|AND|OR|NOT|IN|AS|GROUP|BY|ORDER|HAVING|SUM|COUNT|AVG|MIN|MAX|DISTINCT|CASE|WHEN|THEN|ELSE|END|WITH|UNION|ALL|FETCH|FIRST|ROWS|ONLY|DESC|ASC|BETWEEN|LIKE|IS|NULL|OVER|PARTITION|ROUND|EXTRACT|TO_CHAR|TO_DATE|DATE|NVL|COALESCE|EXISTS|LIMIT|OFFSET|RANK|ROW_NUMBER|DENSE_RANK)\b/gi;

/** Highlight SQL keywords, strings and numbers (enough for reading, not a parser). */
function highlight(sql: string) {
  const parts = sql.split(/('(?:[^']|'')*')/g);
  return parts.map((part, i) => {
    if (part.startsWith("'")) return <span key={i} className="text-amber-300">{part}</span>;
    const tokens = part.split(KEYWORDS);
    return tokens.map((token, j) =>
      j % 2 === 1 ? (
        <span key={`${i}-${j}`} className="font-semibold text-sky-300">{token.toUpperCase()}</span>
      ) : (
        <span key={`${i}-${j}`}>{token}</span>
      ),
    );
  });
}

/** The generated SQL, collapsible, with a copy button. */
export function SqlBlock({ sql }: { sql: string }) {
  const [open, setOpen] = useState(true);
  const [copied, setCopied] = useState(false);
  const copy = async () => {
    await navigator.clipboard.writeText(sql);
    setCopied(true);
    setTimeout(() => setCopied(false), 1500);
  };
  return (
    <div className="overflow-hidden rounded-xl border border-slate-800 bg-slate-900">
      <div className="flex items-center justify-between border-b border-slate-800 px-3 py-1.5">
        <button onClick={() => setOpen(!open)} className="text-xs font-medium text-slate-400 hover:text-slate-200">
          {open ? "▾" : "▸"} SQL
        </button>
        <button onClick={copy} className="rounded-md px-2 py-0.5 text-xs text-slate-400 hover:bg-slate-800 hover:text-slate-200">
          {copied ? "Copied" : "Copy"}
        </button>
      </div>
      {open && (
        <pre className="max-h-80 overflow-auto p-3 font-mono text-[12.5px] leading-relaxed whitespace-pre-wrap text-slate-200">
          {highlight(sql)}
        </pre>
      )}
    </div>
  );
}
