// Renders the output of a CI-skill run in the Summarize tab: the flattened
// alert text plus a one-click download of the firm's branded .docx (decoded
// from the base64 the backend returns — the skill rendered it from the house
// template, so it can't be reproduced client-side).
import { FileDown, Layers, Building2 } from "lucide-react";
import type { SkillRunResult } from "../news/api";
import { Skeleton, TimedSkeletonStages } from "./ui/State";

// Disease acronyms stay ALL-CAPS in the derived label (MASH, not Mash). Mirrors the backend
// _display_label in skills_runtime.py. Extend as new acronym-named indications onboard.
const ACRONYMS = new Set(["MASH", "MASLD", "NASH", "AUD", "ALD", "PBC", "HCC"]);
function prettySkill(id: string): string {
  return id
    .split("-")
    .map((w) => (ACRONYMS.has(w.toUpperCase()) ? w.toUpperCase() : w.charAt(0).toUpperCase() + w.slice(1)))
    .join(" ");
}

function downloadDocx(r: SkillRunResult): void {
  if (!r.docx_base64) return;
  const bytes = Uint8Array.from(atob(r.docx_base64), (c) => c.charCodeAt(0));
  const blob = new Blob([bytes], {
    type: "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
  });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = r.docx_filename || "ci-alert.docx";
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 2000);
}

export function SkillOutput({
  result, isLoading, error,
}: {
  result: SkillRunResult | null;
  isLoading: boolean;
  error?: string | null;
}) {
  if (isLoading) {
    // D4: staged skeleton — labeled timer-driven stages instead of a bare
    // spinner during the long (~10-40s) skill run.
    return (
      <div className="flex-1 flex flex-col p-12">
        <h3 className="text-lg font-bold text-slate-700">Generating branded alert…</h3>
        <p className="text-slate-400 text-sm mt-1.5 max-w-sm">
          Matching the skill's closed corpus and rendering the house .docx.
        </p>
        <div className="max-w-md w-full">
          <TimedSkeletonStages stages={["Gathering sources", "Drafting", "Formatting"]} />
          <Skeleton lines={6} className="mt-2" />
        </div>
      </div>
    );
  }
  if (error) {
    return (
      <div className="flex-1 flex flex-col items-center justify-center p-12 text-center">
        <div className="w-14 h-14 bg-red-50 border border-red-100 rounded-full flex items-center justify-center mb-4">
          <Layers className="w-7 h-7 text-red-300" />
        </div>
        <h3 className="text-lg font-bold text-slate-700 mb-1">Couldn’t generate the alert</h3>
        <p className="text-red-600 text-sm max-w-md">{error}</p>
      </div>
    );
  }
  if (!result) return null;

  return (
    <div className="flex-1 flex flex-col min-h-0">
      <div className="px-6 py-4 border-b border-slate-100 flex items-center justify-between gap-3 flex-wrap">
        <div className="flex items-center gap-2 min-w-0">
          <Layers className="w-4 h-4 text-pharma-accent shrink-0" />
          <span className="text-sm font-bold text-slate-800 truncate">
            {result.headline || prettySkill(result.skill_id)}
          </span>
        </div>
        <button
          onClick={() => downloadDocx(result)}
          disabled={!result.docx_base64}
          className="flex items-center gap-1.5 px-3.5 py-2 text-[13px] font-bold rounded-lg bg-pharma-navy text-white hover:opacity-90 disabled:opacity-40 shrink-0"
        >
          <FileDown className="w-3.5 h-3.5" />
          Download branded .docx
        </button>
      </div>
      <div className="px-6 py-2 flex items-center gap-4 text-[12px] text-slate-500 border-b border-slate-50 flex-wrap">
        <span className="flex items-center gap-1">
          <Layers className="w-3 h-3" />
          {prettySkill(result.skill_id)}
        </span>
        {result.matched_company && (
          <span className="flex items-center gap-1 text-pharma-accent">
            <Building2 className="w-3 h-3" />
            Corpus match: <span className="font-semibold">{result.matched_company}</span>
          </span>
        )}
      </div>
      <div className="flex-1 overflow-y-auto p-6">
        <pre className="whitespace-pre-wrap break-words font-sans text-sm leading-relaxed text-slate-700">
          {result.text}
        </pre>
      </div>
    </div>
  );
}
