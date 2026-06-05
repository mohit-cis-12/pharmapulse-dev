
import { useState, useEffect, useRef } from "react";
import { SummaryTemplate } from "../types";
import { Send, Sparkles, Upload, Layers, FileText } from "lucide-react";
import { motion } from "motion/react";
import * as pdfjsLib from 'pdfjs-dist';
import { newsApi, type AlertSkill } from "../news/api";

// Set the worker source for pdfjs using a reliable CDN approach to avoid Vite bundling issues
if (pdfjsLib.version) {
  pdfjsLib.GlobalWorkerOptions.workerSrc = `https://unpkg.com/pdfjs-dist@${pdfjsLib.version}/build/pdf.worker.mjs`;
}

interface NewsInputProps {
  templates: SummaryTemplate[];
  onSummarize: (text: string, template: SummaryTemplate, customInstructions?: string) => void;
  isLoading: boolean;
  onManageTemplates?: () => void;
  // Run a Claude-style CI skill on the pasted text → branded .docx (primary path).
  onRunSkill?: (text: string, skillId: string, title?: string) => void;
  isRunningSkill?: boolean;
}

export function NewsInput({ templates, onSummarize, isLoading, onManageTemplates, onRunSkill, isRunningSkill }: NewsInputProps) {
  const [text, setText] = useState("");
  const [selectedTemplateId, setSelectedTemplateId] = useState("");
  const [isExtracting, setIsExtracting] = useState(false);
  const [customInstructions, setCustomInstructions] = useState("");
  const [urlInput, setUrlInput] = useState("");
  const [isDragging, setIsDragging] = useState(false);
  const [showAdvanced, setShowAdvanced] = useState(false);
  const fileInputRef = useRef<HTMLInputElement>(null);
  // Generator: CI skills are the primary path (branded .docx from the closed
  // corpus); template summaries are the secondary fallback.
  const [generator, setGenerator] = useState<'skill' | 'template'>('skill');
  const [skills, setSkills] = useState<AlertSkill[]>([]);
  const [selectedSkillId, setSelectedSkillId] = useState("");

  useEffect(() => {
    if (templates.length > 0 && !selectedTemplateId) {
      setSelectedTemplateId(templates[0].id);
    }
  }, [templates, selectedTemplateId]);

  // Load the available skills once; fall back to template mode if none/offline.
  useEffect(() => {
    let active = true;
    newsApi.alertSkills()
      .then((s) => {
        if (!active) return;
        setSkills(s);
        if (s.length) setSelectedSkillId((cur) => cur || s[0].id);
      })
      .catch(() => { if (active) setGenerator('template'); });
    return () => { active = false; };
  }, []);

  const selectedTemplate = templates.find(t => t.id === selectedTemplateId) || templates[0];
  const skillMode = generator === 'skill' && skills.length > 0 && !!onRunSkill;
  const busy = isLoading || !!isRunningSkill;
  const submitSkill = () => {
    if (!onRunSkill || !selectedSkillId || !text.trim()) return;
    const title = text.trim().split('\n')[0].slice(0, 200);
    onRunSkill(text, selectedSkillId, title);
  };

  const extractPdfText = async (file: File): Promise<string> => {
    const arrayBuffer = await file.arrayBuffer();
    const pdf = await pdfjsLib.getDocument({ data: arrayBuffer }).promise;
    let extractedText = '';
    
    for (let i = 1; i <= pdf.numPages; i++) {
      const page = await pdf.getPage(i);
      const content = await page.getTextContent();
      const pageText = content.items.map((item: any) => item.str).join(' ');
      extractedText += `--- Page ${i} ---\n${pageText}\n\n`;
    }
    
    return extractedText;
  };

  const handleFileUpload = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;

    if (file.type === "application/pdf" || file.name.endsWith(".pdf")) {
      try {
        setIsExtracting(true);
        const pdfText = await extractPdfText(file);
        setText((prev) => prev ? prev + '\n\n' + pdfText : pdfText);
      } catch (error) {
        console.error("PDF Extraction Error:", error);
        alert("Failed to extract text from PDF. The file may be password protected or corrupted.");
      } finally {
        setIsExtracting(false);
      }
    } else {
      const reader = new FileReader();
      reader.onload = (event) => {
        setText((prev) => prev ? prev + '\n\n' + (event.target?.result as string) : (event.target?.result as string));
      };
      reader.readAsText(file);
    }

    if (fileInputRef.current) fileInputRef.current.value = '';
  };

  const handleFetchUrl = async () => {
    if (!urlInput) return;
    setIsExtracting(true);
    try {
      // Using jina.ai reader API to get clean markdown from any URL
      const response = await fetch(`https://r.jina.ai/${urlInput}`, {
        headers: {
          'Accept': 'text/plain',
        }
      });
      if (!response.ok) throw new Error("Failed to fetch");
      const textContent = await response.text();
      
      setText((prev) => prev ? prev + '\n\n' + textContent : textContent);
      setUrlInput("");
    } catch (error) {
      console.error(error);
      alert("Failed to fetch content from URL.");
    } finally {
      setIsExtracting(false);
    }
  };

  const onDragOver = (e: React.DragEvent) => {
    e.preventDefault();
    setIsDragging(true);
  };

  const onDragLeave = (e: React.DragEvent) => {
    e.preventDefault();
    setIsDragging(false);
  };

  const onDrop = async (e: React.DragEvent) => {
    e.preventDefault();
    setIsDragging(false);
    if (e.dataTransfer.files && e.dataTransfer.files.length > 0) {
      const files = Array.from(e.dataTransfer.files);
      setIsExtracting(true);
      
      try {
        let combinedText = '';
        for (const file of files) {
          if (file.type === "application/pdf" || file.name.endsWith(".pdf")) {
            const pdfText = await extractPdfText(file);
            combinedText += `\n\n--- ${file.name} ---\n${pdfText}`;
          } else if (file.type.startsWith("text/") || file.name.endsWith(".md") || file.name.endsWith(".csv")) {
            const textContent = await file.text();
            combinedText += `\n\n--- ${file.name} ---\n${textContent}`;
          }
        }
        setText((prev) => prev ? prev + combinedText : combinedText.trim());
      } catch (err) {
        console.error(err);
        alert("Error reading dropped files.");
      } finally {
        setIsExtracting(false);
      }
    }
  };

  return (
    <div className="flex flex-col gap-4">
      <div>
        <div className="flex items-center justify-between mb-3">
          <div className="flex items-center gap-3">
            <label className="block text-sm font-bold uppercase tracking-widest text-slate-500">
              {skillMode ? 'CI Skill' : 'Category'}
            </label>
            {skills.length > 0 && onRunSkill && (
              <div className="flex items-center bg-slate-100 rounded-lg p-0.5 text-[11px] font-bold">
                <button
                  onClick={() => setGenerator('skill')}
                  className={`px-2.5 py-1 rounded-md flex items-center gap-1 transition-all ${generator === 'skill' ? 'bg-white text-pharma-navy shadow-sm' : 'text-slate-500 hover:text-slate-700'}`}
                >
                  <Layers className="w-3 h-3" /> Skill
                </button>
                <button
                  onClick={() => setGenerator('template')}
                  className={`px-2.5 py-1 rounded-md flex items-center gap-1 transition-all ${generator === 'template' ? 'bg-white text-pharma-navy shadow-sm' : 'text-slate-500 hover:text-slate-700'}`}
                >
                  <FileText className="w-3 h-3" /> Template
                </button>
              </div>
            )}
          </div>
          {!skillMode && onManageTemplates && (
            <button
              onClick={onManageTemplates}
              className="text-xs font-semibold text-pharma-accent hover:text-pharma-accent/80 transition-colors"
            >
              + Add / Edit
            </button>
          )}
        </div>
        <div className="grid grid-cols-2 sm:grid-cols-3 gap-2 max-h-44 overflow-y-auto pr-1">
          {skillMode
            ? skills.map((s) => (
                <button
                  key={s.id}
                  onClick={() => setSelectedSkillId(s.id)}
                  title={s.description}
                  className={`px-3 py-3 rounded-lg text-xs font-semibold tracking-tight transition-all flex items-center justify-center border ${
                    selectedSkillId === s.id
                      ? 'bg-pharma-navy text-white border-pharma-navy shadow-md ring-2 ring-pharma-accent/30'
                      : 'bg-white text-slate-600 border-slate-200 hover:border-pharma-accent/50 hover:text-slate-900 hover:shadow-sm'
                  }`}
                >
                  <span className="text-center leading-snug">{s.label.replace(/^Mash /i, '')}</span>
                </button>
              ))
            : templates.map((item) => (
                <button
                  key={item.id}
                  onClick={() => setSelectedTemplateId(item.id)}
                  className={`px-3 py-3 rounded-lg text-xs font-semibold tracking-tight transition-all flex items-center justify-center border ${
                    selectedTemplateId === item.id
                      ? 'bg-pharma-navy text-white border-pharma-navy shadow-md ring-2 ring-pharma-accent/30'
                      : 'bg-white text-slate-600 border-slate-200 hover:border-pharma-accent/50 hover:text-slate-900 hover:shadow-sm'
                  }`}
                >
                  <span className="text-center leading-snug">{item.label}</span>
                </button>
              ))}
        </div>
        {skillMode && (
          <p className="mt-2 text-[11px] text-slate-400">
            Generates the firm's branded <span className="font-semibold text-slate-500">.docx</span> from the skill's closed corpus — paste an earnings / regulatory / deal release below.
          </p>
        )}
      </div>

      <div className="flex-1">
        <div className="flex items-center justify-between mb-3">
          <label className="block text-sm font-bold uppercase tracking-widest text-slate-500">Source Input</label>
          <div className="flex items-center gap-3">
            <div className="flex items-center bg-slate-100 rounded-lg overflow-hidden h-8 hidden sm:flex">
              <input
                type="url"
                placeholder="Paste a URL..."
                value={urlInput}
                onChange={(e) => setUrlInput(e.target.value)}
                onKeyDown={(e) => e.key === 'Enter' && handleFetchUrl()}
                className="bg-transparent text-xs px-3 outline-none w-36 focus:w-52 transition-all text-slate-700 placeholder:text-slate-400"
                disabled={isExtracting}
              />
              <button
                onClick={handleFetchUrl}
                disabled={isExtracting || !urlInput}
                className="px-3 text-xs font-semibold text-slate-500 hover:text-pharma-accent disabled:opacity-50 h-full border-l border-slate-200 transition-colors"
              >
                Fetch
              </button>
            </div>
            <input
              type="file"
              accept=".txt,.md,.csv,.pdf,application/pdf"
              ref={fileInputRef}
              onChange={handleFileUpload}
              multiple
              className="hidden"
            />
            <button
              onClick={() => fileInputRef.current?.click()}
              disabled={isExtracting}
              className="flex items-center gap-1.5 text-xs font-semibold text-slate-500 hover:text-pharma-accent transition-colors disabled:opacity-50"
            >
              {isExtracting ? (
                <motion.div
                  animate={{ rotate: 360 }}
                  transition={{ repeat: Infinity, duration: 1, ease: "linear" }}
                  className="w-3.5 h-3.5 border-2 border-slate-400/30 border-t-slate-400 rounded-full"
                />
              ) : (
                <Upload className="w-3.5 h-3.5" />
              )}
              {isExtracting ? 'Extracting...' : 'Upload'}
            </button>
          </div>
        </div>
        <div
          className={`relative rounded-xl border-2 border-dashed transition-all ${isDragging ? 'border-pharma-accent bg-blue-50/50' : 'border-transparent'}`}
          onDragOver={onDragOver}
          onDragLeave={onDragLeave}
          onDrop={onDrop}
        >
          <textarea
            value={text}
            onChange={(e) => setText(e.target.value)}
            placeholder="Paste raw pharma intel — transcripts, press releases, clinical readouts, or drag & drop files here..."
            className="w-full h-48 p-4 rounded-xl border border-slate-200 focus:ring-2 focus:ring-pharma-accent/20 focus:border-pharma-accent outline-none transition-all resize-none font-sans text-sm leading-relaxed bg-slate-50/40 text-slate-700 placeholder:text-slate-400"
            disabled={isExtracting}
          />
          {isDragging && (
            <div className="absolute inset-0 flex items-center justify-center pointer-events-none rounded-xl bg-blue-50/80 backdrop-blur-[1px]">
              <div className="bg-white text-pharma-accent font-bold text-sm px-5 py-3 rounded-lg shadow border border-pharma-accent/20 flex items-center gap-2">
                <Upload className="w-4 h-4" /> Drop files to append
              </div>
            </div>
          )}
        </div>
      </div>

      <div className="bg-slate-50 border border-slate-100 rounded-xl overflow-hidden">
        <button
          onClick={() => setShowAdvanced(!showAdvanced)}
          className="w-full flex items-center justify-between px-4 py-3 text-xs font-semibold uppercase tracking-wider text-slate-500 hover:text-slate-700 hover:bg-slate-100/60 transition-colors"
        >
          <span>Advanced Options</span>
          <span className="text-pharma-accent text-base leading-none">{showAdvanced ? '−' : '+'}</span>
        </button>
        {showAdvanced && (
          <div className="px-4 pb-4 border-t border-slate-100 pt-3">
            <label className="block text-xs font-bold uppercase tracking-widest text-slate-400 mb-2">Custom Focus Instructions</label>
            <textarea
              value={customInstructions}
              onChange={(e) => setCustomInstructions(e.target.value)}
              placeholder="E.g., Focus strictly on adverse event incidence in the placebo arm, list specific patient count."
              className="w-full h-20 p-3 rounded-lg border border-slate-200 focus:ring-1 focus:ring-pharma-accent/20 focus:border-pharma-accent outline-none transition-all resize-none text-sm bg-white text-slate-600 placeholder:text-slate-400"
            />
          </div>
        )}
      </div>

      <div className="pt-1">
        <button
          onClick={skillMode ? submitSkill : () => onSummarize(text, selectedTemplate, customInstructions)}
          disabled={busy || isExtracting || !text.trim() || (skillMode ? !selectedSkillId : !selectedTemplate)}
          className="w-full bg-pharma-accent hover:bg-pharma-accent/90 disabled:opacity-40 text-white py-4 rounded-xl shadow-md text-sm font-bold flex items-center justify-center gap-2.5 transition-all active:scale-[0.98] tracking-wide"
        >
          {busy ? (
            <>
              <motion.div
                animate={{ rotate: 360 }}
                transition={{ repeat: Infinity, duration: 1, ease: "linear" }}
                className="w-4 h-4 border-2 border-white/30 border-t-white rounded-full"
              />
              {skillMode ? 'Generating branded alert…' : 'Synthesizing...'}
            </>
          ) : skillMode ? (
            <>
              <Layers className="w-4 h-4" />
              Generate Branded Alert
            </>
          ) : (
            <>
              <Sparkles className="w-4 h-4" />
              Process Intelligence
            </>
          )}
        </button>
      </div>
    </div>
  );
}
