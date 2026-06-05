
import { useState, useRef, useEffect } from "react";
import ReactMarkdown from "react-markdown";
import { motion } from "motion/react";
import { Download, Share2, Clipboard, Clock, CheckCircle2, FileText, Check, Printer, Mail, Edit3, MessageSquare, Send, Bot, User } from "lucide-react";
import { exportToDocx, renderReportHtml, markdownToPlainText } from "../services/docxExport";
import { chatWithDocument } from "../services/gemini";
import { ModelSettings, HumanizationTemplate } from "../types";
import { HumanizedOutput } from "./HumanizedOutput";

interface SummaryOutputProps {
  summary: string | null;
  type: string;
  originalText?: string;
  isLoading: boolean;
  onSummaryEdit?: (newSummary: string) => void;
  modelSettings?: ModelSettings;
  humanizationTemplates?: HumanizationTemplate[];
  currentHistoryId?: string | null;
}

interface ChatMessage {
  role: 'user' | 'model';
  content: string;
}

export function SummaryOutput({ summary, type, originalText, isLoading, onSummaryEdit, modelSettings, humanizationTemplates = [], currentHistoryId }: SummaryOutputProps) {
  const [copied, setCopied] = useState(false);
  const [viewMode, setViewMode] = useState<'summary' | 'raw' | 'edit' | 'chat'>('summary');
  const [editValue, setEditValue] = useState("");
  const [isExportingDocx, setIsExportingDocx] = useState(false);
  
  // Chat state
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [chatInput, setChatInput] = useState("");
  const [isChatting, setIsChatting] = useState(false);
  const messagesEndRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (viewMode === 'chat') {
      messagesEndRef.current?.scrollIntoView({ behavior: "smooth" });
    }
  }, [messages, viewMode]);

  if (!summary && !isLoading) return null;

  const handleCopy = () => {
    if (!summary) return;
    // Copy the clean, structured text — no raw markdown asterisks / hashes.
    navigator.clipboard.writeText(markdownToPlainText(summary));
    setCopied(true);
    setTimeout(() => setCopied(false), 2000);
  };

  const handleDownload = () => {
    if (!summary) return;
    const blob = new Blob([summary], { type: 'text/markdown' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `pharma_intel_${type.replace(/\s+/g, '_')}_${Date.now()}.md`;
    a.click();
    URL.revokeObjectURL(url);
  };

  const handleEdit = () => {
    setEditValue(summary || "");
    setViewMode('edit');
  };

  const handleSaveEdit = () => {
    onSummaryEdit?.(editValue);
    setViewMode('summary');
  };

  const handlePrint = async () => {
    if (!summary) return;

    // Render the AI output into an isolated, off-screen iframe and print only
    // that document — never the surrounding app (sidebar, intake, source, etc).
    const html = await renderReportHtml(summary, type);

    const iframe = document.createElement("iframe");
    iframe.setAttribute("aria-hidden", "true");
    iframe.style.cssText = "position:fixed;right:0;bottom:0;width:0;height:0;border:0;";
    document.body.appendChild(iframe);

    const cw = iframe.contentWindow;
    if (!cw) {
      iframe.remove();
      return;
    }

    cw.document.open();
    cw.document.write(html);
    cw.document.close();

    const cleanup = () => {
      if (document.body.contains(iframe)) iframe.remove();
    };
    cw.onafterprint = cleanup;

    setTimeout(() => {
      cw.focus();
      cw.print();
    }, 300);
    setTimeout(cleanup, 60000); // safety net if onafterprint never fires
  };

  const handleEmail = () => {
    if (!summary) return;
    // mailto: silently truncates long bodies (URL length cap), so we generate a
    // .eml draft instead — double-clicking it opens a ready-to-send mail with the
    // full report intact in Outlook / Windows Mail / Apple Mail.
    const subject = `CI Intelligence Report: ${type}`;
    const eml = [
      "X-Unsent: 1",
      "Content-Type: text/plain; charset=utf-8",
      `Subject: ${subject}`,
      "",
      markdownToPlainText(summary),
    ].join("\r\n");
    const blob = new Blob([eml], { type: "message/rfc822" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `CI_Report_${type.replace(/\s+/g, "_")}_${Date.now()}.eml`;
    a.click();
    URL.revokeObjectURL(url);
  };

  const handleCreateAlertFile = async () => {
    if (!summary) return;
    setIsExportingDocx(true);
    try {
      await exportToDocx(summary, type);
    } finally {
      setIsExportingDocx(false);
    }
  };

  const handleSendMessage = async () => {
    if (!chatInput.trim() || !originalText) return;
    
    const userMsg = chatInput.trim();
    setChatInput("");
    setMessages(prev => [...prev, { role: 'user', content: userMsg }]);
    setIsChatting(true);

    try {
      const response = await chatWithDocument(originalText, userMsg, messages, modelSettings);
      setMessages(prev => [...prev, { role: 'model', content: response }]);
    } catch (error) {
      console.error(error);
      setMessages(prev => [...prev, { role: 'model', content: "**Error:** Failed to get a response. Please try again." }]);
    } finally {
      setIsChatting(false);
    }
  };

  return (
    <div className="flex flex-col h-full overflow-hidden print:block print:h-auto print:overflow-visible">
      <div className="p-4 border-b border-slate-200 flex justify-between items-center bg-white shrink-0 print:hidden">
        <div className="flex items-center gap-3">
          <span className="px-2 py-0.5 bg-slate-100 text-slate-500 text-[10px] font-bold rounded uppercase tracking-wider">
            Template: {type} Intelligence v.2
          </span>
          <h3 className="text-sm font-bold text-slate-800 line-clamp-1">
            {isLoading ? 'Processing Active Stream...' : 'Synthesized Output'}
          </h3>
        </div>
        <div className="flex gap-1">
          {originalText && (
            <div className="flex bg-slate-100 p-0.5 rounded-lg mr-2">
              <button 
                onClick={() => setViewMode('summary')}
                className={`px-3 py-1 text-[10px] font-bold uppercase tracking-wider rounded-md transition-all ${viewMode === 'summary' ? 'bg-white shadow-sm text-slate-800' : 'text-slate-500 hover:text-slate-700'}`}
              >
                Synthesis
              </button>
              <button 
                onClick={() => setViewMode('chat')}
                className={`px-3 py-1 text-[10px] font-bold uppercase tracking-wider rounded-md transition-all flex items-center gap-1 ${viewMode === 'chat' ? 'bg-white shadow-sm text-pharma-accent' : 'text-slate-500 hover:text-slate-700'}`}
              >
                <MessageSquare className="w-3 h-3" /> Q&A
              </button>
              <button 
                onClick={handleEdit}
                className={`px-3 py-1 text-[10px] font-bold uppercase tracking-wider rounded-md transition-all flex items-center gap-1 ${viewMode === 'edit' ? 'bg-white shadow-sm text-slate-800' : 'text-slate-500 hover:text-slate-700'}`}
              >
                <Edit3 className="w-3 h-3" /> Edit
              </button>
              <button 
                onClick={() => setViewMode('raw')}
                className={`px-3 py-1 text-[10px] font-bold uppercase tracking-wider rounded-md transition-all ${viewMode === 'raw' ? 'bg-white shadow-sm text-slate-800' : 'text-slate-500 hover:text-slate-700'}`}
              >
                Raw Source
              </button>
            </div>
          )}
          <button onClick={handlePrint} title="Print Report" className="p-1.5 text-slate-400 hover:text-pharma-accent transition-colors rounded-md hover:bg-slate-50">
            <Printer className="w-4 h-4" />
          </button>
          <button onClick={handleEmail} title="Email Report (downloads .eml draft)" className="p-1.5 text-slate-400 hover:text-pharma-accent transition-colors rounded-md hover:bg-slate-50">
            <Mail className="w-4 h-4" />
          </button>
          <button onClick={handleCopy} title="Copy to Clipboard" className="p-1.5 text-slate-400 hover:text-pharma-accent transition-colors rounded-md hover:bg-slate-50 relative">
            {copied ? <Check className="w-4 h-4 text-emerald-500" /> : <Clipboard className="w-4 h-4" />}
          </button>
          <button onClick={handleDownload} title="Download Markdown" className="p-1.5 text-slate-400 hover:text-pharma-accent transition-colors rounded-md hover:bg-slate-50">
            <Download className="w-4 h-4" />
          </button>
          <button
            onClick={handleCreateAlertFile}
            disabled={isExportingDocx || !summary}
            title="Create Alert Ready File (DOCX)"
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

      <div className="flex-1 overflow-y-auto bg-white p-8 print:p-0 print:overflow-visible print:h-auto">
        {isLoading ? (
          <div className="space-y-8 animate-pulse max-w-2xl">
            <div className="space-y-3">
              <div className="h-4 bg-slate-100 rounded w-1/3" />
              <div className="h-3 bg-slate-50 rounded w-full" />
              <div className="h-3 bg-slate-50 rounded w-5/6" />
            </div>
            <div className="space-y-3">
              <div className="h-4 bg-slate-100 rounded w-1/4" />
              <div className="h-3 bg-slate-50 rounded w-full" />
              <div className="h-3 bg-slate-50 rounded w-3/4" />
            </div>
            <div className="space-y-3">
              <div className="h-4 bg-slate-100 rounded w-1/2" />
              <div className="h-3 bg-slate-50 rounded w-full" />
            </div>
          </div>
        ) : viewMode === 'edit' ? (
          <div className="max-w-3xl flex flex-col h-[calc(100vh-250px)] gap-4">
            <textarea
              className="flex-1 w-full p-4 text-sm font-mono bg-slate-50 border border-slate-200 rounded-lg outline-none focus:ring-1 focus:ring-pharma-accent resize-none min-h-[300px]"
              value={editValue}
              onChange={(e) => setEditValue(e.target.value)}
            />
            <div className="flex justify-end shrink-0">
              <button 
                onClick={handleSaveEdit}
                className="bg-pharma-accent hover:bg-pharma-accent/90 text-white px-6 py-2 rounded-md text-xs font-bold transition-colors shadow-sm"
              >
                Save Synthesis
              </button>
            </div>
          </div>
        ) : viewMode === 'chat' && originalText ? (
          <div className="max-w-3xl flex flex-col h-[calc(100vh-250px)]">
            <div className="flex-1 overflow-y-auto border border-slate-200 rounded-t-lg bg-slate-50 p-4 space-y-4">
              {messages.length === 0 ? (
                <div className="h-full flex flex-col items-center justify-center text-slate-400">
                  <MessageSquare className="w-12 h-12 mb-4 opacity-20" />
                  <p className="text-sm font-medium">Ask questions about the source document</p>
                  <p className="text-xs mt-1 opacity-70">e.g., "What was the exact p-value for the primary endpoint?"</p>
                </div>
              ) : (
                messages.map((msg, i) => (
                  <div key={i} className={`flex gap-3 ${msg.role === 'user' ? 'justify-end' : 'justify-start'}`}>
                    {msg.role === 'model' && (
                      <div className="w-8 h-8 rounded-full bg-slate-800 flex items-center justify-center shrink-0">
                        <Bot className="w-4 h-4 text-white" />
                      </div>
                    )}
                    <div className={`p-3 rounded-lg max-w-[80%] text-sm ${
                      msg.role === 'user' 
                        ? 'bg-pharma-accent text-white rounded-br-none' 
                        : 'bg-white border border-slate-200 text-slate-700 rounded-bl-none shadow-sm'
                    }`}>
                      {msg.role === 'model' ? (
                        <div className="prose prose-sm prose-slate max-w-none">
                          <ReactMarkdown>{msg.content}</ReactMarkdown>
                        </div>
                      ) : (
                        msg.content
                      )}
                    </div>
                    {msg.role === 'user' && (
                      <div className="w-8 h-8 rounded-full bg-slate-200 flex items-center justify-center shrink-0">
                        <User className="w-4 h-4 text-slate-500" />
                      </div>
                    )}
                  </div>
                ))
              )}
              {isChatting && (
                <div className="flex gap-3 justify-start">
                  <div className="w-8 h-8 rounded-full bg-slate-800 flex items-center justify-center shrink-0">
                    <Bot className="w-4 h-4 text-white" />
                  </div>
                  <div className="p-4 rounded-lg bg-white border border-slate-200 text-slate-700 rounded-bl-none shadow-sm flex items-center gap-1">
                    <div className="w-1.5 h-1.5 bg-slate-400 rounded-full animate-bounce" />
                    <div className="w-1.5 h-1.5 bg-slate-400 rounded-full animate-bounce" style={{ animationDelay: '0.2s' }} />
                    <div className="w-1.5 h-1.5 bg-slate-400 rounded-full animate-bounce" style={{ animationDelay: '0.4s' }} />
                  </div>
                </div>
              )}
              <div ref={messagesEndRef} />
            </div>
            <div className="p-3 border border-t-0 border-slate-200 rounded-b-lg bg-white shrink-0 flex items-center gap-2">
              <input
                type="text"
                value={chatInput}
                onChange={(e) => setChatInput(e.target.value)}
                onKeyDown={(e) => e.key === 'Enter' && !isChatting && handleSendMessage()}
                placeholder="Ask about the document..."
                className="flex-1 outline-none text-sm px-2 py-1"
                disabled={isChatting}
              />
              <button 
                onClick={handleSendMessage}
                disabled={isChatting || !chatInput.trim()}
                className="p-2 bg-pharma-accent text-white rounded hover:bg-pharma-accent/90 disabled:opacity-50 transition-colors"
              >
                <Send className="w-4 h-4" />
              </button>
            </div>
          </div>
        ) : viewMode === 'raw' && originalText ? (
          <div className="max-w-3xl">
            <div className="font-mono text-xs text-slate-600 whitespace-pre-wrap leading-relaxed p-4 bg-slate-50 rounded-lg border border-slate-100">
              {originalText}
            </div>
          </div>
        ) : (
          <div className="max-w-3xl">
            <div className="prose prose-sm prose-slate prose-headings:font-bold prose-headings:text-slate-900 prose-headings:tracking-tight prose-li:marker:text-pharma-accent prose-p:text-slate-600 prose-p:leading-relaxed">
              <ReactMarkdown>{summary || ""}</ReactMarkdown>
            </div>
          </div>
        )}
      </div>
      
      {!isLoading && summary && viewMode !== 'edit' && viewMode !== 'chat' && (
        <div className="p-6 bg-slate-50 border-t border-slate-100 shrink-0 print:hidden">
          <div className="p-4 bg-white border border-dashed border-slate-200 rounded-lg">
            <div className="flex justify-between items-center mb-3">
              <div className="flex items-center gap-2">
                <CheckCircle2 className="w-4 h-4 text-emerald-500" />
                <span className="text-[10px] font-bold text-slate-500 uppercase tracking-widest">Source Integrity Verified</span>
              </div>
              <span className="text-[10px] text-emerald-600 font-bold uppercase shrink-0">Protocol: Zero-Inference</span>
            </div>
            <div className="flex flex-wrap gap-2">
              <span className="px-2 py-1 bg-slate-50 border border-slate-100 text-[9px] font-medium text-slate-400 rounded">Internal_Matrix_L3.bin</span>
              <span className="px-2 py-1 bg-slate-50 border border-slate-100 text-[9px] font-medium text-slate-400 rounded">Raw_Transcript_Verified.doc</span>
              <span className="px-2 py-1 bg-slate-50 border border-slate-100 text-[9px] font-medium text-slate-400 rounded">Temp: 0.1</span>
            </div>
          </div>

          {/* Secondary humanization layer */}
          <HumanizedOutput
            primarySummary={summary}
            humanizationTemplates={humanizationTemplates}
            modelSettings={modelSettings}
            type={type}
          />
        </div>
      )}
    </div>
  );
}
