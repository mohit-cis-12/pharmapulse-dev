// Shared top navigation rendered across every app mode.
//
// Lifted out of NewsApp so the four tabs (News / Summarize / Agent / Workflow)
// stay visible no matter which mode is active. The previous design only showed
// these tabs inside the News tree, which made Summarize unreachable as a tab.
import { useEffect, useRef, useState } from 'react';
import { LayoutDashboard, FlaskConical, Shield, LogOut, Bell, Radar, ListChecks, ExternalLink, Moon, Sun, Rows3, Rows2 } from 'lucide-react';
import { useAuth } from '../auth/AuthContext';
import { api, type NotificationItem } from '../pipeline/api';
import { isDark, toggleTheme, isCompact, toggleCompact } from '../theme';
import logoUrl from '../assets/logo.jpg';

export type AppMode = 'news' | 'analysis' | 'pipeline' | 'agent' | 'admin' | 'workflow' | 'competitors' | 'intelligence' | 'brief' | 'liveevents';

export function TopNav({
  appMode,
  onSwitchMode,
}: {
  appMode: AppMode;
  onSwitchMode: (mode: AppMode) => void;
}) {
  const [menuOpen, setMenuOpen] = useState(false);
  const [dark, setDark] = useState(isDark());
  const [compact, setCompact] = useState(isCompact());
  const { user, isAdmin, logout, can, canViewSection } = useAuth();
  const initial = (user?.name || user?.email || '?').trim().charAt(0).toUpperCase();
  return (
    <header className="h-[57px] shrink-0 bg-white border-b border-slate-200 flex items-center px-6 gap-7 sticky top-0 z-30">
      {/* Brand */}
      <div className="flex items-center">
        <img src={logoUrl} alt="CI Scientists" className="h-9 w-auto" />
      </div>

      {/* Primary tabs — zoned: read (Brief/News/Intelligence/Competitors) ·
          work (Summarize/Agent/Workflow) · operate (Console). Labels are
          load-bearing test anchors; never rename them. */}
      <nav className="flex items-center gap-1">
        {canViewSection('brief') && (
          <NavTab
            label="Brief"
            active={appMode === 'brief'}
            onClick={() => onSwitchMode('brief')}
          />
        )}
        {canViewSection('news') && (
          <NavTab
            label="News"
            active={appMode === 'news'}
            onClick={() => onSwitchMode('news')}
          />
        )}
        {canViewSection('intelligence') && (
          <NavTab
            label="Intelligence"
            active={appMode === 'intelligence'}
            onClick={() => onSwitchMode('intelligence')}
          />
        )}
        {canViewSection('competitors') && (
          <NavTab
            label="Competitors"
            active={appMode === 'competitors'}
            onClick={() => onSwitchMode('competitors')}
          />
        )}
        <NavDivider />
        {canViewSection('summarize') && (
          <NavTab
            label="Summarize"
            active={appMode === 'analysis'}
            onClick={() => onSwitchMode('analysis')}
          />
        )}
        {canViewSection('agent') && (
          <NavTab
            label="Agent"
            active={appMode === 'agent'}
            onClick={() => onSwitchMode('agent')}
          />
        )}
        {canViewSection('workflow') &&
          (can('config.workflows') ? (
            <NavTab
              label="Workflow"
              active={appMode === 'workflow'}
              onClick={() => onSwitchMode('workflow')}
            />
          ) : (
            <NavTab label="Workflow" beta />
          ))}
        {canViewSection('liveevents') && (
          <NavTab
            label="Live Events"
            active={appMode === 'liveevents'}
            onClick={() => onSwitchMode('liveevents')}
          />
        )}
        {/* Console is gated by view.pipeline like every other tab. It used to render
            unconditionally and simply do nothing when a restricted member clicked it. */}
        {canViewSection('pipeline') && (
          <>
            <NavDivider />
            <NavTab
              label="Console"
              active={appMode === 'pipeline'}
              onClick={() => onSwitchMode('pipeline')}
            />
          </>
        )}
      </nav>

      <div className="flex-1" />

      <NotificationBell onSwitchMode={onSwitchMode} />

      <button
        onClick={() => setDark(toggleTheme())}
        title={dark ? 'Switch to light mode' : 'Switch to dark mode'}
        aria-label="Toggle dark mode"
        className="text-slate-500 hover:text-brand transition-colors"
      >
        {dark ? <Sun className="w-[18px] h-[18px]" /> : <Moon className="w-[18px] h-[18px]" />}
      </button>

      <button
        onClick={() => setCompact(toggleCompact())}
        title={compact ? 'Comfortable density' : 'Compact density'}
        aria-label="Toggle compact density"
        className="text-slate-500 hover:text-brand transition-colors"
      >
        {compact ? <Rows3 className="w-[18px] h-[18px]" /> : <Rows2 className="w-[18px] h-[18px]" />}
      </button>

      <button
        onClick={() => {
          const ctx = `\n\n---\nPage: ${appMode}\nUser: ${user?.email ?? 'unknown'}\nURL: ${window.location.href}`;
          window.location.href =
            `mailto:support@ciscientists.com?subject=${encodeURIComponent('CI Scientists — issue report')}` +
            `&body=${encodeURIComponent('Describe the issue:' + ctx)}`;
        }}
        className="text-[13px] font-medium text-slate-500 hover:text-brand transition-colors"
      >
        Report an issue
      </button>

      {/* Account menu — still exposes the pipeline console as a quick jump,
          while the dashboards live as proper tabs. */}
      <div className="relative">
        <button
          onClick={() => setMenuOpen((v) => !v)}
          className="w-8 h-8 rounded-full bg-brand-100 text-brand font-bold text-sm flex items-center justify-center hover:ring-2 hover:ring-brand-100 transition-all"
        >
          {initial}
        </button>
        {menuOpen && (
          <>
            <div className="fixed inset-0 z-10" onClick={() => setMenuOpen(false)} />
            <div className="absolute right-0 mt-2 w-60 bg-white border border-slate-200 rounded-lg shadow-lg z-20 py-1">
              {user && (
                <div className="px-3 pt-2 pb-2 border-b border-slate-100">
                  <p className="text-sm font-bold text-slate-800 truncate">
                    {user.name || user.email}
                  </p>
                  <p className="text-[11px] text-slate-400 truncate">{user.email}</p>
                  <span className="inline-block mt-1 text-[10px] uppercase tracking-wider font-bold text-brand bg-brand/10 px-1.5 py-0.5 rounded">
                    {isAdmin ? 'Admin' : 'Member'}
                  </span>
                </div>
              )}

              {isAdmin && (
                <>
                  <p className="px-3 pt-2 pb-1 text-[10px] uppercase tracking-wider text-slate-400 font-bold">
                    Admin
                  </p>
                  <MenuItem
                    icon={Shield}
                    label="Team & Access"
                    onClick={() => { setMenuOpen(false); onSwitchMode('admin'); }}
                  />
                </>
              )}

              <p className="px-3 pt-2 pb-1 text-[10px] uppercase tracking-wider text-slate-400 font-bold">
                Operations
              </p>
              {canViewSection('pipeline') && (
                <MenuItem
                  icon={LayoutDashboard}
                  label="Pipeline Console"
                  onClick={() => { setMenuOpen(false); onSwitchMode('pipeline'); }}
                />
              )}
              {canViewSection('summarize') && (
                <MenuItem
                  icon={FlaskConical}
                  label="Summarize Hub"
                  onClick={() => { setMenuOpen(false); onSwitchMode('analysis'); }}
                />
              )}

              <div className="border-t border-slate-100 mt-1 pt-1">
                <MenuItem
                  icon={LogOut}
                  label="Sign out"
                  onClick={() => { setMenuOpen(false); logout(); }}
                />
              </div>
            </div>
          </>
        )}
      </div>
    </header>
  );
}

function NotificationBell({ onSwitchMode }: { onSwitchMode: (mode: AppMode) => void }) {
  const [open, setOpen] = useState(false);
  const [items, setItems] = useState<NotificationItem[]>([]);
  const [badge, setBadge] = useState(0);
  const [loaded, setLoaded] = useState(false);
  const timer = useRef<ReturnType<typeof setInterval> | null>(null);

  const load = async () => {
    try {
      const res = await api.getNotifications();
      setItems(res.items);
      setBadge(res.badge);
      setLoaded(true);
    } catch {
      /* silent — bell is non-critical */
    }
  };

  useEffect(() => {
    void load();
    timer.current = setInterval(() => void load(), 60000);
    return () => { if (timer.current) clearInterval(timer.current); };
  }, []);

  const onItem = (it: NotificationItem) => {
    setOpen(false);
    if (it.kind === 'review') { onSwitchMode('pipeline'); return; }
    if (it.url) { window.open(it.url, '_blank', 'noopener'); return; }
    onSwitchMode('intelligence');
  };

  return (
    <div className="relative">
      <button
        onClick={() => { setOpen((v) => !v); if (!open) void load(); }}
        className="relative p-1.5 text-slate-500 hover:text-brand transition-colors"
        title="Notifications"
        aria-label="Notifications"
      >
        <Bell className="w-5 h-5" />
        {badge > 0 && (
          <span className="absolute -top-0.5 -right-0.5 min-w-[16px] h-4 px-1 rounded-full bg-rose-500 text-white text-[10px] font-bold flex items-center justify-center">
            {badge > 99 ? '99+' : badge}
          </span>
        )}
      </button>
      {open && (
        <>
          <div className="fixed inset-0 z-10" onClick={() => setOpen(false)} />
          <div className="absolute right-0 mt-2 w-80 bg-white border border-slate-200 rounded-lg shadow-lg z-20 max-h-[70vh] overflow-y-auto">
            <div className="px-3 py-2.5 border-b border-slate-100 flex items-center justify-between">
              <span className="text-sm font-bold text-slate-700">Notifications</span>
              {badge > 0 && <span className="text-[11px] text-slate-400">{badge} item{badge !== 1 ? 's' : ''}</span>}
            </div>
            {loaded && items.length === 0 ? (
              <div className="px-3 py-8 text-center text-sm text-slate-400">You're all caught up.</div>
            ) : (
              <div className="divide-y divide-slate-50">
                {items.map((it, i) => {
                  const Icon = it.kind === 'review' ? ListChecks : Radar;
                  return (
                    <button
                      key={i}
                      onClick={() => onItem(it)}
                      className="w-full text-left px-3 py-2.5 hover:bg-brand-50 transition-colors flex items-start gap-2.5"
                    >
                      <Icon className={`w-4 h-4 mt-0.5 shrink-0 ${it.kind === 'review' ? 'text-amber-500' : 'text-brand'}`} />
                      <div className="flex-1 min-w-0">
                        <p className="text-[13px] font-semibold text-slate-700 leading-snug line-clamp-2">{it.title}</p>
                        {it.subtitle && <p className="text-[11px] text-slate-400 line-clamp-2">{it.subtitle}</p>}
                      </div>
                      {it.url && <ExternalLink className="w-3 h-3 text-slate-300 mt-1 shrink-0" />}
                    </button>
                  );
                })}
              </div>
            )}
          </div>
        </>
      )}
    </div>
  );
}

function NavDivider() {
  return <span aria-hidden className="w-px h-5 bg-slate-200 mx-1.5" />;
}

function NavTab({
  label, active, beta, onClick,
}: {
  label: string;
  active?: boolean;
  beta?: boolean;
  onClick?: () => void;
}) {
  const clickable = !beta && onClick;
  return (
    <button
      onClick={clickable ? onClick : undefined}
      disabled={!clickable}
      aria-current={active ? 'page' : undefined}
      className={`relative flex items-center gap-1.5 px-3 py-2 text-[14px] font-semibold rounded-md transition-colors ${
        active
          ? 'text-brand'
          : clickable
            ? 'text-slate-500 hover:text-brand cursor-pointer'
            : 'text-slate-400 cursor-default'
      }`}
    >
      {label}
      {beta && (
        <span className="text-[9px] uppercase font-bold text-slate-400 bg-slate-100 px-1 py-0.5 rounded">
          Beta
        </span>
      )}
      {active && (
        <span className="absolute -bottom-[10px] left-2 right-2 h-[2.5px] bg-brand rounded-full" />
      )}
    </button>
  );
}

function MenuItem({
  icon: Icon, label, onClick,
}: {
  icon: typeof LayoutDashboard;
  label: string;
  onClick: () => void;
}) {
  return (
    <button
      onClick={onClick}
      className="w-full flex items-center gap-2.5 px-3 py-2 text-[13px] text-slate-600 hover:bg-brand-50 hover:text-brand transition-colors"
    >
      <Icon className="w-4 h-4" />
      {label}
    </button>
  );
}
