import { useState, useEffect } from "react";
import { ModelSettings } from "../types";
import { Settings, Save, Server, Globe2, AlertCircle, Cpu } from "lucide-react";

interface SettingsManagerProps {
  settings: ModelSettings;
  onSave: (settings: ModelSettings) => void;
}

export function SettingsManager({ settings, onSave }: SettingsManagerProps) {
  const [localSettings, setLocalSettings] = useState<ModelSettings>(() => {
    if (settings.provider) return settings;
    return {
      ...settings,
      provider: settings.useLocalModel ? 'local' : 'gemini'
    };
  });
  const [saved, setSaved] = useState(false);

  useEffect(() => {
    setLocalSettings(prev => ({
      ...settings,
      provider: settings.provider || (settings.useLocalModel ? 'local' : 'gemini')
    }));
  }, [settings]);

  const handleSave = () => {
    onSave(localSettings);
    setSaved(true);
    setTimeout(() => setSaved(false), 2000);
  };

  return (
    <div className="flex flex-col h-full bg-white border border-slate-200 rounded-lg overflow-hidden relative">
      <div className="p-4 border-b border-slate-100 bg-slate-50 flex items-center justify-between">
        <h3 className="text-xs font-bold uppercase tracking-tight text-slate-500 flex items-center gap-2">
          <Settings className="w-4 h-4 text-pharma-accent" /> AI Engine Settings
        </h3>
      </div>

      <div className="flex-1 overflow-y-auto p-6 space-y-8">
        <div className="space-y-4 max-w-2xl">
          <div>
            <h4 className="text-sm font-bold text-slate-800 mb-1">Model Provider</h4>
            <p className="text-xs text-slate-500 mb-4">Choose whether to process intelligence using the cloud (Gemini/OpenAI) or a local model running on your machine.</p>
            
            <div className="flex flex-col gap-4">
              <label className={`flex-1 flex flex-col p-4 rounded-lg border-2 cursor-pointer transition-all ${localSettings.provider === 'gemini' ? 'border-pharma-accent bg-blue-50/50' : 'border-slate-200 hover:border-slate-300'}`}>
                <div className="flex items-center gap-2 mb-2">
                  <input 
                    type="radio" 
                    name="provider" 
                    checked={localSettings.provider === 'gemini'} 
                    onChange={() => setLocalSettings(prev => ({...prev, provider: 'gemini', useLocalModel: false}))}
                    className="text-pharma-accent focus:ring-pharma-accent"
                  />
                  <Globe2 className="w-4 h-4 text-slate-600" />
                  <span className="text-sm font-bold text-slate-800">Cloud API (Gemini)</span>
                </div>
                <p className="text-xs text-slate-500 pl-6">Default option. High accuracy, robust infrastructure.</p>
              </label>

              <label className={`flex-1 flex flex-col p-4 rounded-lg border-2 cursor-pointer transition-all ${localSettings.provider === 'openai' ? 'border-pharma-accent bg-blue-50/50' : 'border-slate-200 hover:border-slate-300'}`}>
                <div className="flex items-center gap-2 mb-2">
                  <input 
                    type="radio" 
                    name="provider" 
                    checked={localSettings.provider === 'openai'} 
                    onChange={() => setLocalSettings(prev => ({...prev, provider: 'openai', useLocalModel: false}))}
                    className="text-pharma-accent focus:ring-pharma-accent"
                  />
                  <Cpu className="w-4 h-4 text-slate-600" />
                  <span className="text-sm font-bold text-slate-800">OpenAI</span>
                </div>
                <p className="text-xs text-slate-500 pl-6">Use your OpenAI API key for models like GPT-4o-mini.</p>
              </label>

              <label className={`flex-1 flex flex-col p-4 rounded-lg border-2 cursor-pointer transition-all ${localSettings.provider === 'local' ? 'border-pharma-accent bg-blue-50/50' : 'border-slate-200 hover:border-slate-300'}`}>
                <div className="flex items-center gap-2 mb-2">
                  <input 
                    type="radio" 
                    name="provider" 
                    checked={localSettings.provider === 'local'} 
                    onChange={() => setLocalSettings(prev => ({...prev, provider: 'local', useLocalModel: true}))}
                    className="text-pharma-accent focus:ring-pharma-accent"
                  />
                  <Server className="w-4 h-4 text-slate-600" />
                  <span className="text-sm font-bold text-slate-800">Local Environment</span>
                </div>
                <p className="text-xs text-slate-500 pl-6">Run on your PC (e.g. Ollama, LM Studio). Ensure CORS is enabled.</p>
              </label>
            </div>
          </div>

          {localSettings.provider === 'local' && (
            <div className="bg-slate-50 p-6 rounded-lg border border-slate-200 space-y-4 animate-in fade-in slide-in-from-top-4 duration-300">
              <div className="flex gap-2 items-start text-amber-600 bg-amber-50 p-3 rounded text-xs">
                <AlertCircle className="w-4 h-4 shrink-0 mt-0.5" />
                <p>
                  <strong>Requirement:</strong> Ensure your local model server (like Ollama) allows cross-origin requests. 
                  For Ollama, you may need to start it with <code className="bg-amber-100 px-1 rounded">OLLAMA_ORIGINS="*" ollama serve</code>.
                </p>
              </div>

              <div>
                <label className="block text-xs font-bold uppercase tracking-wider text-slate-700 mb-2">Local Endpoint URL</label>
                <input 
                  type="text" 
                  value={localSettings.localEndpoint}
                  onChange={(e) => setLocalSettings(prev => ({...prev, localEndpoint: e.target.value}))}
                  placeholder="http://localhost:11434/v1/chat/completions"
                  className="w-full p-2.5 rounded border border-slate-300 focus:ring-1 focus:ring-pharma-accent outline-none text-sm font-mono"
                />
                <p className="text-[10px] text-slate-500 mt-1">Must be an OpenAI-compatible /v1/chat/completions endpoint.</p>
              </div>

              <div>
                <label className="block text-xs font-bold uppercase tracking-wider text-slate-700 mb-2">Model Name</label>
                <input 
                  type="text" 
                  value={localSettings.localModelName}
                  onChange={(e) => setLocalSettings(prev => ({...prev, localModelName: e.target.value}))}
                  placeholder="llama3"
                  className="w-full p-2.5 rounded border border-slate-300 focus:ring-1 focus:ring-pharma-accent outline-none text-sm font-mono"
                />
              </div>
            </div>
          )}

          {localSettings.provider === 'openai' && (
            <div className="bg-slate-50 p-6 rounded-lg border border-slate-200 space-y-4 animate-in fade-in slide-in-from-top-4 duration-300">
              <div>
                <label className="block text-xs font-bold uppercase tracking-wider text-slate-700 mb-2">OpenAI API Key</label>
                <input 
                  type="password" 
                  value={localSettings.openAIApiKey || ''}
                  onChange={(e) => setLocalSettings(prev => ({...prev, openAIApiKey: e.target.value}))}
                  placeholder="sk-..."
                  className="w-full p-2.5 rounded border border-slate-300 focus:ring-1 focus:ring-pharma-accent outline-none text-sm font-mono"
                />
                <p className="text-[10px] text-slate-500 mt-1">Your API key is only stored locally in your browser.</p>
              </div>

              <div>
                <label className="block text-xs font-bold uppercase tracking-wider text-slate-700 mb-2">Model Name</label>
                <select 
                  value={localSettings.openAIModelName || 'gpt-4o-mini'}
                  onChange={(e) => setLocalSettings(prev => ({...prev, openAIModelName: e.target.value}))}
                  className="w-full p-2.5 rounded border border-slate-300 focus:ring-1 focus:ring-pharma-accent outline-none text-sm font-mono bg-white"
                >
                  <option value="gpt-5.4">gpt-5.4 (Latest)</option>
                  <option value="gpt-4o-mini">gpt-4o-mini (Default, Cost-effective)</option>
                  <option value="gpt-4o">gpt-4o (High intelligence)</option>
                  <option value="o3-mini">o3-mini (Reasoning)</option>
                  <option value="o1-preview">o1-preview (Advanced reasoning)</option>
                  <option value="o1-mini">o1-mini (Fast reasoning)</option>
                  <option value="gpt-4-turbo">gpt-4-turbo</option>
                  <option value="gpt-3.5-turbo">gpt-3.5-turbo (Legacy)</option>
                </select>
              </div>
            </div>
          )}
        </div>
      </div>

      <div className="p-4 border-t border-slate-100 bg-slate-50 flex items-center justify-between">
        <span className="text-xs text-emerald-600 font-bold transition-opacity" style={{ opacity: saved ? 1 : 0 }}>
          Settings successfully saved
        </span>
        <button 
          onClick={handleSave}
          className="bg-pharma-accent text-white px-6 py-2 rounded-md hover:bg-pharma-accent/90 transition-colors shadow-sm text-sm font-bold flex items-center gap-2"
        >
          <Save className="w-4 h-4" /> Save Configuration
        </button>
      </div>
    </div>
  );
}
