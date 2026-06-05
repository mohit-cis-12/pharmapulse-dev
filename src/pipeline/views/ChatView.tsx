// Search Assistant — RAG question answering over the article archive.
import { useEffect, useRef, useState } from 'react';
import { Send, Sparkles, ExternalLink, User } from 'lucide-react';
import { api, type ChatSource } from '../api';

interface Turn {
  question: string;
  answer: string | null;       // null while loading
  sources: ChatSource[];
  error?: string;
}

const SUGGESTIONS = [
  'What has Madrigal announced in MASH recently?',
  'Summarize recent Novo Nordisk obesity developments.',
  'Which competitors had Phase 3 readouts this quarter?',
  'What are the top regulatory actions in MASH?',
];

export function ChatView() {
  const [turns, setTurns] = useState<Turn[]>([]);
  const [input, setInput] = useState('');
  const [busy, setBusy] = useState(false);
  const endRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    endRef.current?.scrollIntoView({ behavior: 'smooth' });
  }, [turns]);

  const ask = async (question: string) => {
    const q = question.trim();
    if (!q || busy) return;
    setInput('');
    setBusy(true);
    setTurns((t) => [...t, { question: q, answer: null, sources: [] }]);
    try {
      const res = await api.chat(q);
      setTurns((t) => {
        const next = [...t];
        next[next.length - 1] = {
          question: q, answer: res.answer, sources: res.sources,
        };
        return next;
      });
    } catch (e) {
      setTurns((t) => {
        const next = [...t];
        next[next.length - 1] = {
          question: q, answer: null, sources: [],
          error: e instanceof Error ? e.message : 'Request failed',
        };
        return next;
      });
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="flex flex-col" style={{ minHeight: '70vh' }}>
      <div className="mb-5">
        <h2 className="text-2xl font-bold text-slate-800 tracking-tight flex items-center gap-2">
          <Sparkles className="w-6 h-6 text-pharma-accent" /> Search Assistant
        </h2>
        <p className="text-sm text-slate-400 mt-1">
          Ask questions about the archive — answers cite the articles they draw from.
        </p>
      </div>

      {/* Transcript */}
      <div className="flex-1 space-y-5">
        {turns.length === 0 && (
          <div className="bg-white border border-slate-200 rounded-xl p-6">
            <p className="text-sm font-semibold text-slate-600 mb-3">
              Try asking…
            </p>
            <div className="flex flex-col gap-2">
              {SUGGESTIONS.map((s) => (
                <button
                  key={s}
                  onClick={() => ask(s)}
                  className="text-left text-[13px] text-slate-600 bg-slate-50 hover:bg-slate-100 border border-slate-200 rounded-lg px-3 py-2 transition-colors"
                >
                  {s}
                </button>
              ))}
            </div>
          </div>
        )}

        {turns.map((turn, i) => (
          <div key={i} className="space-y-3">
            {/* Question */}
            <div className="flex items-start gap-3 justify-end">
              <div className="bg-pharma-accent text-white rounded-xl rounded-tr-sm px-4 py-2.5 max-w-[80%]">
                <p className="text-[14px]">{turn.question}</p>
              </div>
              <div className="w-8 h-8 rounded-full bg-slate-200 flex items-center justify-center shrink-0">
                <User className="w-4 h-4 text-slate-500" />
              </div>
            </div>

            {/* Answer */}
            <div className="flex items-start gap-3">
              <div className="w-8 h-8 rounded-full bg-pharma-accent/10 flex items-center justify-center shrink-0">
                <Sparkles className="w-4 h-4 text-pharma-accent" />
              </div>
              <div className="bg-white border border-slate-200 rounded-xl rounded-tl-sm px-4 py-3 max-w-[80%] min-w-0">
                {turn.answer === null && !turn.error && (
                  <p className="text-[13px] text-slate-400 animate-pulse">
                    Searching the archive…
                  </p>
                )}
                {turn.error && (
                  <p className="text-[13px] text-red-600">{turn.error}</p>
                )}
                {turn.answer !== null && (
                  <>
                    <p className="text-[14px] text-slate-700 leading-relaxed whitespace-pre-wrap">
                      {turn.answer}
                    </p>
                    {turn.sources.length > 0 && (
                      <div className="mt-3 pt-3 border-t border-slate-100">
                        <p className="text-[11px] font-bold uppercase tracking-wide text-slate-400 mb-1.5">
                          Sources
                        </p>
                        <div className="space-y-1">
                          {turn.sources.map((s) => (
                            <a
                              key={s.n}
                              href={s.url}
                              target="_blank"
                              rel="noreferrer"
                              className="flex items-start gap-1.5 text-[12px] text-slate-600 hover:text-pharma-accent group"
                            >
                              <span className="font-bold text-slate-400 shrink-0">
                                [{s.n}]
                              </span>
                              <span className="truncate">{s.title}</span>
                              <ExternalLink className="w-3 h-3 shrink-0 opacity-0 group-hover:opacity-100" />
                            </a>
                          ))}
                        </div>
                      </div>
                    )}
                  </>
                )}
              </div>
            </div>
          </div>
        ))}
        <div ref={endRef} />
      </div>

      {/* Input */}
      <div className="sticky bottom-0 pt-4 mt-4 bg-slate-50">
        <div className="flex gap-2">
          <input
            value={input}
            onChange={(e) => setInput(e.target.value)}
            onKeyDown={(e) => e.key === 'Enter' && ask(input)}
            placeholder="Ask about companies, molecules, trials, regulatory news…"
            disabled={busy}
            className="flex-1 px-4 py-3 text-sm bg-white border border-slate-200 rounded-lg outline-none focus:border-pharma-accent disabled:opacity-60"
          />
          <button
            onClick={() => ask(input)}
            disabled={busy || !input.trim()}
            className="flex items-center gap-1.5 px-5 py-3 text-sm font-bold rounded-lg bg-pharma-accent text-white hover:opacity-90 disabled:opacity-40"
          >
            <Send className="w-4 h-4" /> Ask
          </button>
        </div>
      </div>
    </div>
  );
}
