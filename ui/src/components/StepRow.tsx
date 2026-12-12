import type { ReactNode } from "react";
import type { StepStatus } from "@/lib/types";
import { Check, Cross, Spinner } from "./icons";

const BADGE: Record<StepStatus, string> = {
  pending: "bg-slate-100 text-slate-400 ring-slate-200",
  running: "bg-indigo-50 text-indigo-600 ring-indigo-200",
  done: "bg-emerald-50 text-emerald-600 ring-emerald-200",
  failed: "bg-rose-50 text-rose-600 ring-rose-200",
  skipped: "bg-slate-50 text-slate-300 ring-slate-200",
};

function Badge({ status, index }: { status: StepStatus; index: number }) {
  return (
    <span className={`flex h-7 w-7 shrink-0 items-center justify-center rounded-full ring-1 ${BADGE[status]}`}>
      {status === "running" ? <Spinner /> : status === "done" ? <Check /> : status === "failed" ? <Cross /> : <span className="text-xs font-semibold">{index}</span>}
    </span>
  );
}

/** One step of the progress of a turn: number or state icon, title and details. */
export function StepRow({
  index,
  title,
  status,
  detail,
  last = false,
}: {
  index: number;
  title: string;
  status: StepStatus;
  detail?: ReactNode;
  last?: boolean;
}) {
  return (
    <div className="relative flex gap-3">
      {!last && <span className="absolute left-3.5 top-8 bottom-0 w-px bg-slate-200" aria-hidden />}
      <Badge status={status} index={index} />
      <div className="min-w-0 flex-1 pb-4">
        <p className={`text-sm font-medium ${status === "skipped" || status === "pending" ? "text-slate-400" : "text-slate-800"}`}>
          {title}
          {status === "running" && <span className="ml-2 text-xs font-normal text-indigo-500">in progress…</span>}
          {status === "skipped" && <span className="ml-2 text-xs font-normal">skipped</span>}
        </p>
        {detail && <div className="mt-1 text-xs text-slate-500">{detail}</div>}
      </div>
    </div>
  );
}
