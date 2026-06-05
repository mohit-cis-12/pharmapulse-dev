import { useState } from "react";
import ReactMarkdown from "react-markdown";
import { motion } from "motion/react";
import { Download, Clipboard, Check, Printer, Mail, Edit3, FileText, RefreshCw, Wand2, ChevronDown } from "lucide-react";
import { exportToDocx, renderReportHtml, markdownToPlainText } from "../services/docxExport";
import { generateHumanizedVersion } from "../services/gemini";
import { HumanizationTemplate, ModelSettings } from "../types";

interface HumanizedOutputProps {
  primarySummary: string | null;
  humanizationTemplates: HumanizationTemplate[];
  modelSettings?: ModelSettings;
  type: string;
}

export function HumanizedOutput({ primarySummary, humanizationTemplates, modelSettings, type }: HumanizedOutputProps) {
  const [selectedTemplateId, setSelectedTemplateId] = useState<string>(humanizationTemplates[0]?.id ?? "");
  const [humanizedText, setHumanizedText] = useState<string | null>(null);
  const [isGenerating, setIsGenerating] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [viewMode, setViewMode] = useState<"summary" | "edit" | "raw">("summary");
  const [editValue, setEditValue] = useState("");
  const [copied, setCopied] = useState(false);
  const [isExportingDocx, setIsExportingDocx] = useState(false);

  const selectedTemplate = humanizationTemplates.find(t => t.id === selectedTemplateId);

  const handleGenerate = async () => {
    if (!primarySummary || !selectedTemplate) return;
    setIsGenerating(true);
    setError(null);
    try {
      const result = await generateHumanizedVersion(primarySummary, selectedTemplate, modelSettings);
      setHumanizedText(result);
      setViewMode("summary");
    } catch (err: any) {
      setError(err?.message ?? "Failed to generate. Please try again.");
    } finally {
      setIsGenerating(false);
    }
  };

  const handleCopy = () => {
    if (!humanizedText) return;
    navigator.clipboard.writeText(markdownToPlainText(humanizedText));
    setCopied(true);
    setTimeout(() => setCopied(false), 2000);
  };

  const handleDownload = () => {
    if (!humanizedText) return;
    const blob = new Blob([humanizedText], { type: "text/markdown" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `humanized_${type.replace(/\s+/g, "_")}_${Date.now()}.md`;
    a.click();
    URL.revokeObjectURL(url);
  };

  const handlePrint = async () => {
    if (!humanizedText) return;
    const html = await renderReportHtml(humanizedText, `${type} (Analyst Style)`);
    const iframe = document.createElement("iframe");
    iframe.setAttribute("aria-hidden", "true");
    iframe.style.cssText = "position:fixed;right:0;bottom:0;width:0;height:0;border:0;";
    document.body.appendChild(iframe);
    const cw = iframe.contentWindow;
    if (!cw) { iframe.remove(); return; }
    cw.document.open();
    cw.document.write(html);
    cw.document.close();
    const cleanup = () => { if (document.body.contains(iframe)) iframe.remove(); };
    cw.onafterprint = cleanup;
    setTimeout(() => { cw.focus(); cw.print(); }, 300);
    setTimeout(cleanup, 60000);
  };

  const handleEmail = () => {
    if (!humanizedText) return;
    const subject = `CI Intelligence Report (Analyst Style): ${type}`;
    const eml = [
      "X-Unsent: 1",
      "Content-Type: text/plain; charset=utf-8",
      `Subject: ${subject}`,
      "",
      markdownToPlainText(humanizedText),
    ].join("\r\n");
    const blob = new Blob([eml], { type: "message/rfc822" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `CI_AnalystStyle_${type.replace(/\s+/g, "_")}_${Date.now()}.eml`;
    a.click();
    URL.revokeObjectURL(url);
  };

  const handleCreateAlertFile = async () => {
    if (!humanizedText) return;
    setIsExportingDocx(true);
    try {
      await exportToDocx(humanizedText, `${type} — Analyst Style`);
    } finally {
      setIsExportingDocx(false);
    }
  };

  const handleSaveEdit = () => {
    setHumanizedText(editValue);
    setViewMode("summary");
  };

  if (!primarySummary) return null;

  return (
    <div className="mt-6 border border-purple-100 rounded-xl overflow-hidden bg-white shadow-sm print:hidden">
      {/* Header */}
      <div className="px-6 py-4 border-b border-purple-100 bg-gradient-to-r from-purple-50/60 to-slate-50/60">
        <div className="flex items-center justify-between">
          <div className="flex items-center gap-2.5">
            <div className="w-7 h-7 rounded-full bg-purple-100 flex items-center justify-center">
              <Wand2 className="w-3.5 h-3.5 text-purple-600" />
            </div>
            <div>
              <h3 className="text-sm font-bold text-slate-800 tracking-tight">Humanized Analyst Output</h3>
              <p className="text-[10px] text-slate-400 mt-0.5">Natural analyst-style rewrite of the structured summary above</p>
            </div>
          </div>

          {/* Template selector + Generate button */}
          <div className="flex items-center gap-2">
            {humanizationTemplates.length > 0 ? (
              <div className="relative">
                <select
                  value={selectedTemplateId}
                  onChange={e => setSelectedTemplateId(e.target.value)}
                  className="appearance-none pl-3 pr-8 py-1.5 text-[10px] font-bold border border-purple-200 rounded-lg bg-white text-slate-600 focus:outline-none focus:ring-1 focus:ring-purple-300 cursor-pointer"
                >
                  {humanizationTemplates.map(t => (
                    <option key={t.id} value={t.id}>{t.label}</option>
                  ))}
                </select>
                <ChevronDown className="absolute right-2 top-1/2 -translate-y-1/2 w-3 h-3 text-slate-400 pointer-events-none" />
              </div>
            ) : (
              <span className="text-[10px] text-slate-400 italic">Configure a writing style template first</span>
            )}

            <button
              onClick={handleGenerate}
              disabled={isGenerating || !selectedTemplate || !primarySummary}
              className="flex items-center gap-1.5 px-3 py-1.5 bg-purple-600 text-white rounded-lg text-[10px] font-bold hover:bg-purple-700 disabled:opacity-40 transition-colors shadow-sm"
            >
              {isGenerating ? (
                <>
                  <motion.div
                    className="w-3 h-3 border-2 border-white/40 border-t-white rounded-full"
                    animate={{ rotate: 360 }}
                    transition={{ repeat: Infinity, duration: 0.8, ease: "linear" }}
                  />
                  Generating...
                </>
              ) : (
                <>
                  <Wand2 className="w-3 h-3" />
                  {humanizedText ? "Regenerate" : "Generate Human-Style Writing"}
                </>
              )}
            </button>
          </div>
        </div>
      </div>

      {/* Loading state */}
      {isGenerating && (
        <div className="px-6 py-10 flex flex-col items-center justify-center gap-3 text-slate-400">
          <motion.div
            className="w-8 h-8 border-2 border-purple-200 border-t-purple-500 rounded-full"
            animate={{ rotate: 360 }}
            transition={{ repeat: Infinity, duration: 1, ease: "linear" }}
          />
          <p className="text-xs font-medium">Generating analyst-style version...</p>
          <p className="text-[10px] text-slate-300">This usually takes 5–15 seconds</p>
        </div>
      )}

      {/* Error state */}
      {!isGenerating && error && (
        <div className="px-6 py-6">
          <div className="p-4 bg-red-50 border border-red-100 rounded-lg flex items-start gap-3">
            <div className="flex-1">
              <p className="text-xs font-bold text-red-700">Generation failed</p>
              <p className="text-[10px] text-red-500 mt-1">{error}</p>
            </div>
            <button
              onClick={handleGenerate}
              className="flex items-center gap-1 px-2 py-1 text-[10px] font-bold text-red-600 border border-red-200 rounded hover:bg-red-100 transition-colors"
            >
              <RefreshCw className="w-3 h-3" /> Retry
            </button>
          </div>
        </div>
      )}

      {/* Content */}
      {!isGenerating && humanizedText && (
        <>
          {/* Toolbar */}
          <div className="px-6 py-2 border-b border-slate-100 flex justify-between items-center bg-white">
            <div className="flex bg-slate-100 p-0.5 rounded-lg">
              <button
                onClick={() => setViewMode("summary")}
                className={`px-3 py-1 text-[10px] font-bold uppercase tracking-wider rounded-md transition-all ${viewMode === "summary" ? "bg-white shadow-sm text-slate-800" : "text-slate-500 hover:text-slate-700"}`}
              >
                Analyst Draft
              </button>
              <button
                onClick={() => { setEditValue(humanizedText); setViewMode("edit"); }}
                className={`px-3 py-1 text-[10px] font-bold uppercase tracking-wider rounded-md transition-all flex items-center gap-1 ${viewMode === "edit" ? "bg-white shadow-sm text-slate-800" : "text-slate-500 hover:text-slate-700"}`}
              >
                <Edit3 className="w-3 h-3" /> Edit
              </button>
              <button
                onClick={() => setViewMode("raw")}
                className={`px-3 py-1 text-[10px] font-bold uppercase tracking-wider rounded-md transition-all ${viewMode === "raw" ? "bg-white shadow-sm text-slate-800" : "text-slate-500 hover:text-slate-700"}`}
              >
                Raw
              </button>
            </div>

            <div className="flex gap-1">
              <button onClick={handlePrint} title="Print" className="p-1.5 text-slate-400 hover:text-purple-600 transition-colors rounded-md hover:bg-purple-50">
                <Printer className="w-4 h-4" />
              </button>
              <button onClick={handleEmail} title="Email" className="p-1.5 text-slate-400 hover:text-purple-600 transition-colors rounded-md hover:bg-purple-50">
                <Mail className="w-4 h-4" />
              </button>
              <button onClick={handleCopy} title="Copy" className="p-1.5 text-slate-400 hover:text-purple-600 transition-colors rounded-md hover:bg-purple-50">
                {copied ? <Check className="w-4 h-4 text-emerald-500" /> : <Clipboard className="w-4 h-4" />}
              </button>
              <button onClick={handleDownload} title="Download Markdown" className="p-1.5 text-slate-400 hover:text-purple-600 transition-colors rounded-md hover:bg-purple-50">
                <Download className="w-4 h-4" />
              </button>
              <button
                onClick={handleCreateAlertFile}
                disabled={isExportingDocx}
                title="Create Alert File (DOCX)"
                className="p-1.5 text-slate-400 hover:text-emerald-600 transition-colors rounded-md hover:bg-slate-50 disabled:opacity-40"
              >
                {isExportingDocx ? (
                  <motion.div
                    className="w-4 h-4 border-2 border-slate-300 border-t-emerald-500 rounded-full"
                    animate={{ rotate: 360 }}
                    transition={{ repeat: Infinity, duration: 1, ease: "linear" }}
                  />
                ) : (
                  <FileText className="w-4 h-4" />
                )}
              </button>
            </div>
          </div>

          {/* Output content */}
          <div className="p-8">
            {viewMode === "edit" ? (
              <div className="flex flex-col gap-4">
                <textarea
                  className="w-full min-h-[300px] p-4 text-sm font-mono bg-slate-50 border border-slate-200 rounded-lg outline-none focus:ring-1 focus:ring-purple-300 resize-none"
                  value={editValue}
                  onChange={e => setEditValue(e.target.value)}
                />
                <div className="flex justify-end">
                  <button
                    onClick={handleSaveEdit}
                    className="bg-purple-600 hover:bg-purple-700 text-white px-6 py-2 rounded-md text-xs font-bold transition-colors shadow-sm"
                  >
                    Save Edit
                  </button>
                </div>
              </div>
            ) : viewMode === "raw" ? (
              <div className="font-mono text-xs text-slate-600 whitespace-pre-wrap leading-relaxed p-4 bg-slate-50 rounded-lg border border-slate-100">
                {humanizedText}
              </div>
            ) : (
              <div className="prose prose-sm prose-slate prose-headings:font-bold prose-headings:text-slate-900 prose-headings:tracking-tight prose-li:marker:text-purple-400 prose-p:text-slate-600 prose-p:leading-relaxed max-w-3xl">
                <ReactMarkdown>{humanizedText}</ReactMarkdown>
              </div>
            )}
          </div>

          {/* Footer badge */}
          <div className="px-6 pb-5">
            <div className="p-3 bg-purple-50/50 border border-purple-100/60 rounded-lg flex items-center justify-between">
              <div className="flex items-center gap-2">
                <Wand2 className="w-3.5 h-3.5 text-purple-400" />
                <span className="text-[9px] font-bold text-purple-400 uppercase tracking-widest">Analyst Style Layer</span>
              </div>
              <div className="flex items-center gap-3">
                <span className="text-[9px] text-slate-300">Style: {selectedTemplate?.label}</span>
                <span className="text-[9px] text-emerald-500 font-bold uppercase">Facts Preserved</span>
                <span className="text-[9px] text-slate-300">Temp: 0.4</span>
              </div>
            </div>
          </div>
        </>
      )}

      {/* Empty state when not yet generated */}
      {!isGenerating && !humanizedText && !error && (
        <div className="px-6 py-8 flex flex-col items-center gap-2 text-slate-300">
          <Wand2 className="w-8 h-8 opacity-30" />
          <p className="text-xs text-center">
            Select a writing style and click <span className="font-bold text-purple-400">Generate Human-Style Writing</span> to transform the structured summary into natural analyst prose.
          </p>
        </div>
      )}
    </div>
  );
}
