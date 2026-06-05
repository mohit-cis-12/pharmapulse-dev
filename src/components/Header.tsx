import { useState, useEffect, useRef } from "react";
import { User, Bell, Pencil, Check } from "lucide-react";
import { UserProfile } from "../types";

interface HeaderProps {
  profile: UserProfile;
  onSaveProfile: (profile: UserProfile) => void;
}

export function Header({ profile, onSaveProfile }: HeaderProps) {
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState<UserProfile>(profile);
  const popoverRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    setDraft(profile);
  }, [profile]);

  useEffect(() => {
    if (!editing) return;
    const handler = (e: MouseEvent) => {
      if (popoverRef.current && !popoverRef.current.contains(e.target as Node)) {
        setEditing(false);
      }
    };
    document.addEventListener("mousedown", handler);
    return () => document.removeEventListener("mousedown", handler);
  }, [editing]);

  const save = () => {
    onSaveProfile({
      name: draft.name.trim() || "CI Analyst",
      role: draft.role.trim() || "Competitive Intelligence",
    });
    setEditing(false);
  };

  return (
    <header className="h-16 bg-white border-b border-slate-200 flex items-center justify-between px-8 shrink-0 print:hidden">
      <div className="flex items-center gap-4">
        <span className="text-xs font-medium text-slate-400 uppercase tracking-widest">Summarization Engine</span>
        <div className="h-4 w-[1px] bg-slate-200"></div>
        <h2 className="text-sm font-semibold text-slate-700">CI Scientists 0.9 <span className="text-slate-400 font-normal ml-1">Strict Context Protocol</span></h2>
      </div>

      <div className="flex items-center gap-6">
        <div className="flex items-center gap-4">
          <button className="p-2 text-slate-400 hover:text-slate-600 transition-colors relative">
            <Bell className="w-5 h-5" />
            <span className="absolute top-2 right-2 w-2 h-2 bg-pharma-accent rounded-full border-2 border-white"></span>
          </button>
          <button className="px-4 py-1.5 bg-pharma-accent text-white text-xs font-semibold rounded shadow-sm hover:bg-pharma-accent/90 transition-colors">
            Manual Import
          </button>
        </div>
        <div className="h-4 w-[1px] bg-slate-200"></div>

        <div className="relative" ref={popoverRef}>
          <button
            onClick={() => setEditing(v => !v)}
            title="Edit your profile"
            className="flex items-center gap-3 group"
          >
            <div className="text-right hidden sm:block">
              <p className="text-xs font-bold text-slate-900 flex items-center justify-end gap-1">
                {profile.name}
                <Pencil className="w-3 h-3 text-slate-300 group-hover:text-pharma-accent transition-colors" />
              </p>
              <p className="text-[10px] text-slate-400">{profile.role}</p>
            </div>
            <div className="w-8 h-8 rounded-full bg-slate-100 flex items-center justify-center group-hover:bg-slate-200 transition-colors">
              <User className="w-4 h-4 text-slate-400" />
            </div>
          </button>

          {editing && (
            <div className="absolute right-0 top-12 z-50 w-64 bg-white border border-slate-200 rounded-lg shadow-lg p-4 space-y-3">
              <p className="text-[10px] font-bold uppercase tracking-widest text-slate-400">Edit Profile</p>
              <div>
                <label className="block text-[10px] font-bold uppercase tracking-wider text-slate-500 mb-1">Name</label>
                <input
                  type="text"
                  value={draft.name}
                  onChange={(e) => setDraft({ ...draft, name: e.target.value })}
                  onKeyDown={(e) => e.key === "Enter" && save()}
                  placeholder="Your name"
                  autoFocus
                  className="w-full p-2 text-xs border border-slate-200 rounded outline-none focus:ring-1 focus:ring-pharma-accent"
                />
              </div>
              <div>
                <label className="block text-[10px] font-bold uppercase tracking-wider text-slate-500 mb-1">Role / Title</label>
                <input
                  type="text"
                  value={draft.role}
                  onChange={(e) => setDraft({ ...draft, role: e.target.value })}
                  onKeyDown={(e) => e.key === "Enter" && save()}
                  placeholder="Your role"
                  className="w-full p-2 text-xs border border-slate-200 rounded outline-none focus:ring-1 focus:ring-pharma-accent"
                />
              </div>
              <button
                onClick={save}
                className="w-full bg-pharma-accent text-white py-1.5 rounded text-xs font-bold flex items-center justify-center gap-1.5 hover:bg-pharma-accent/90 transition-colors"
              >
                <Check className="w-3.5 h-3.5" /> Save
              </button>
            </div>
          )}
        </div>
      </div>
    </header>
  );
}
