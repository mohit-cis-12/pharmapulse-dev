// Admin panel — manage team accounts and per-account permissions.
// Only rendered for admins (App gates the route, backend enforces /admin/*).
import { useEffect, useState, type ReactNode } from 'react';
import {
  Loader2,
  Plus,
  RefreshCw,
  Shield,
  Trash2,
  UserPlus,
  X,
} from 'lucide-react';

import { AiModelsSettings } from '../news/AiModelsSettings';
import { LiveTranscriptionSettings } from '../news/LiveTranscriptionSettings';
import FeatureFlagsAdmin from '../onboarding/FeatureFlagsAdmin';
import ScalingAdmin from '../onboarding/ScalingAdmin';
import { AlertRules } from './AlertRules';
import { ResolutionQueue } from './ResolutionQueue';
import { useAuth } from './AuthContext';
import {
  type AdminUser,
  type PermissionInfo,
  type AuditItem,
  createUser,
  deleteUser,
  getAuditLog,
  listFeeds,
  listPermissions,
  listUsers,
  setUserIndications,
  updateUser,
} from './adminApi';

export function AdminPanel() {
  const { user: me, refresh: refreshMe } = useAuth();
  const [tab, setTab] = useState<'team' | 'indications' | 'flags' | 'ai' | 'live' | 'resolution' | 'alerts'>('team');
  const [users, setUsers] = useState<AdminUser[]>([]);
  const [permissions, setPermissions] = useState<PermissionInfo[]>([]);
  const [feeds, setFeeds] = useState<string[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [showCreate, setShowCreate] = useState(false);
  const [audit, setAudit] = useState<AuditItem[]>([]);

  const load = async () => {
    setError(null);
    try {
      // listFeeds only powers the feed picker; if it fails the Team tab must still render
      // its users. Same best-effort treatment the audit log already gets below.
      const [u, p, f] = await Promise.all([
        listUsers(),
        listPermissions(),
        listFeeds().catch(() => [] as string[]),
      ]);
      setUsers(u);
      setPermissions(p);
      setFeeds(f);
      getAuditLog(50).then(setAudit).catch(() => { /* audit best-effort */ });
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    void load();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  return (
    <div className="flex-1 min-h-0 overflow-y-auto bg-slate-50">
      <div className="max-w-5xl mx-auto w-full p-6 md:p-8">
        <div className="flex items-center justify-between mb-6">
          <div className="flex items-center gap-2.5">
            <div className="w-9 h-9 rounded-lg bg-brand/10 flex items-center justify-center">
              <Shield className="w-5 h-5 text-brand" />
            </div>
            <div className="flex items-center gap-1 bg-white border border-slate-200 rounded-lg p-1">
              <button
                onClick={() => setTab('team')}
                className={`px-3 py-1.5 rounded-md text-sm font-semibold transition-colors ${
                  tab === 'team' ? 'bg-brand text-white' : 'text-slate-500 hover:text-brand'
                }`}
              >
                Team &amp; Access
              </button>
              <button
                onClick={() => setTab('indications')}
                className={`px-3 py-1.5 rounded-md text-sm font-semibold transition-colors ${
                  tab === 'indications' ? 'bg-brand text-white' : 'text-slate-500 hover:text-brand'
                }`}
              >
                Indications
              </button>
              <button
                onClick={() => setTab('flags')}
                className={`px-3 py-1.5 rounded-md text-sm font-semibold transition-colors ${
                  tab === 'flags' ? 'bg-brand text-white' : 'text-slate-500 hover:text-brand'
                }`}
              >
                Feature flags
              </button>
              <button
                onClick={() => setTab('ai')}
                className={`px-3 py-1.5 rounded-md text-sm font-semibold transition-colors ${
                  tab === 'ai' ? 'bg-brand text-white' : 'text-slate-500 hover:text-brand'
                }`}
              >
                AI Models
              </button>
              <button
                onClick={() => setTab('live')}
                className={`px-3 py-1.5 rounded-md text-sm font-semibold transition-colors ${
                  tab === 'live' ? 'bg-brand text-white' : 'text-slate-500 hover:text-brand'
                }`}
              >
                Live Models
              </button>
              <button
                onClick={() => setTab('resolution')}
                className={`px-3 py-1.5 rounded-md text-sm font-semibold transition-colors ${
                  tab === 'resolution' ? 'bg-brand text-white' : 'text-slate-500 hover:text-brand'
                }`}
              >
                Resolution
              </button>
              <button
                onClick={() => setTab('alerts')}
                className={`px-3 py-1.5 rounded-md text-sm font-semibold transition-colors ${
                  tab === 'alerts' ? 'bg-brand text-white' : 'text-slate-500 hover:text-brand'
                }`}
              >
                Alert rules
              </button>
            </div>
          </div>
          {tab === 'team' && (
            <div className="flex items-center gap-2">
              <button
                onClick={() => void load()}
                className="p-2 text-slate-400 hover:text-brand transition-colors"
                title="Refresh"
              >
                <RefreshCw className="w-4 h-4" />
              </button>
              <button
                onClick={() => setShowCreate((v) => !v)}
                className="flex items-center gap-1.5 bg-brand text-white px-3 py-2 rounded-md text-sm font-semibold hover:bg-brand-dark transition-colors"
              >
                <Plus className="w-4 h-4" /> New user
              </button>
            </div>
          )}
        </div>

        {tab === 'indications' ? (
          <ScalingAdmin />
        ) : tab === 'flags' ? (
          <FeatureFlagsAdmin />
        ) : tab === 'ai' ? (
          <AiModelsSettings />
        ) : tab === 'live' ? (
          <LiveTranscriptionSettings />
        ) : tab === 'resolution' ? (
          <ResolutionQueue />
        ) : tab === 'alerts' ? (
          <AlertRules />
        ) : loading ? (
          <div className="flex items-center justify-center py-16">
            <Loader2 className="w-6 h-6 animate-spin text-brand" />
          </div>
        ) : (
          <>
            {error && (
              <div className="text-xs text-red-600 bg-red-50 border border-red-200 rounded-md px-3 py-2 mb-4">
                {error}
              </div>
            )}

            {showCreate && (
              <CreateUserForm
                permissions={permissions}
                onClose={() => setShowCreate(false)}
                onCreated={async () => {
                  setShowCreate(false);
                  await load();
                }}
              />
            )}

            <div className="space-y-3">
              {users.map((u) => (
                <UserCard
                  key={u.id}
                  user={u}
                  permissions={permissions}
                  feeds={feeds}
                  isSelf={u.id === me?.id}
                  onChanged={async () => {
                    await load();
                    // If the admin edited their own account, refresh own session too.
                    if (u.id === me?.id) await refreshMe();
                  }}
                />
              ))}
            </div>

            {/* Admin action audit log (G101) */}
            <div className="mt-8">
              <h2 className="text-sm font-bold text-slate-800 mb-3">Admin audit log</h2>
              {audit.length === 0 ? (
                <p className="text-sm text-slate-400 bg-white border border-slate-200 rounded-xl p-5">No admin actions recorded yet.</p>
              ) : (
                <div className="bg-white border border-slate-200 rounded-xl divide-y divide-slate-100">
                  {audit.map((a) => (
                    <div key={a.id} className="flex items-center gap-3 px-4 py-2.5 text-sm">
                      <span className="text-[11px] font-mono font-bold text-brand bg-brand/10 px-1.5 py-0.5 rounded shrink-0">{a.action}</span>
                      <span className="text-slate-600 flex-1 min-w-0 truncate">{a.target || ''}{a.detail ? ` · ${a.detail}` : ''}</span>
                      <span className="text-[11px] text-slate-400 shrink-0">{a.user_email}</span>
                      <span className="text-[11px] text-slate-400 shrink-0">{a.created_at ? new Date(a.created_at).toLocaleString() : ''}</span>
                    </div>
                  ))}
                </div>
              )}
            </div>
          </>
        )}
      </div>
    </div>
  );
}

// ── Create user ───────────────────────────────────────────────────────────────

function CreateUserForm({
  permissions,
  onClose,
  onCreated,
}: {
  permissions: PermissionInfo[];
  onClose: () => void;
  onCreated: () => void | Promise<void>;
}) {
  const [email, setEmail] = useState('');
  const [name, setName] = useState('');
  const [password, setPassword] = useState('');
  const [role, setRole] = useState<'admin' | 'member'>('member');
  const [granted, setGranted] = useState<string[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const toggle = (key: string) =>
    setGranted((g) => (g.includes(key) ? g.filter((k) => k !== key) : [...g, key]));

  const submit = async () => {
    setBusy(true);
    setError(null);
    try {
      await createUser({
        email: email.trim(),
        name: name.trim() || undefined,
        password,
        role,
        permissions: role === 'admin' ? [] : granted,
      });
      await onCreated();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="bg-white border border-slate-200 rounded-xl shadow-sm p-5 mb-4">
      <div className="flex items-center justify-between mb-4">
        <h2 className="text-sm font-bold text-slate-800 flex items-center gap-2">
          <UserPlus className="w-4 h-4 text-brand" /> New team member
        </h2>
        <button onClick={onClose} className="text-slate-400 hover:text-slate-600">
          <X className="w-4 h-4" />
        </button>
      </div>

      {error && (
        <div className="text-xs text-red-600 bg-red-50 border border-red-200 rounded-md px-3 py-2 mb-3">
          {error}
        </div>
      )}

      <div className="grid grid-cols-1 sm:grid-cols-3 gap-3 mb-4">
        <Field label="Email">
          <input
            type="email"
            value={email}
            onChange={(e) => setEmail(e.target.value)}
            className={inputCls}
            placeholder="person@example.com"
          />
        </Field>
        <Field label="Name">
          <input
            type="text"
            value={name}
            onChange={(e) => setName(e.target.value)}
            className={inputCls}
            placeholder="Full name"
          />
        </Field>
        <Field label="Temp password (min 8)">
          <input
            type="text"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            className={inputCls}
            placeholder="they change it later"
          />
        </Field>
      </div>

      <RoleAndPermissions
        role={role}
        onRole={setRole}
        permissions={permissions}
        granted={granted}
        onToggle={toggle}
        onGranted={setGranted}
      />

      <div className="flex justify-end gap-2 mt-4">
        <button
          onClick={onClose}
          className="px-3 py-2 text-sm font-semibold text-slate-500 hover:text-slate-700"
        >
          Cancel
        </button>
        <button
          onClick={() => void submit()}
          disabled={busy}
          className="flex items-center gap-1.5 bg-brand text-white px-4 py-2 rounded-md text-sm font-bold hover:bg-brand-dark transition-colors disabled:opacity-60"
        >
          {busy && <Loader2 className="w-4 h-4 animate-spin" />} Create account
        </button>
      </div>
    </div>
  );
}

// ── Existing user card ─────────────────────────────────────────────────────────

function UserCard({
  user,
  permissions,
  feeds,
  isSelf,
  onChanged,
}: {
  user: AdminUser;
  permissions: PermissionInfo[];
  feeds: string[];
  isSelf: boolean;
  onChanged: () => void | Promise<void>;
}) {
  const [role, setRole] = useState<'admin' | 'member'>(
    user.role === 'admin' ? 'admin' : 'member',
  );
  const [granted, setGranted] = useState<string[]>(user.permissions);
  const [feedKeys, setFeedKeys] = useState<string[]>(user.indications ?? []);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [resetPw, setResetPw] = useState('');

  const savedFeeds = user.indications ?? [];
  const dirty =
    role !== (user.role === 'admin' ? 'admin' : 'member') ||
    JSON.stringify([...granted].sort()) !==
      JSON.stringify([...user.permissions].sort()) ||
    JSON.stringify([...feedKeys].sort()) !== JSON.stringify([...savedFeeds].sort());

  const toggle = (key: string) =>
    setGranted((g) => (g.includes(key) ? g.filter((k) => k !== key) : [...g, key]));

  const run = async (fn: () => Promise<unknown>) => {
    setBusy(true);
    setError(null);
    try {
      await fn();
      await onChanged();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="bg-white border border-slate-200 rounded-xl shadow-sm p-5">
      <div className="flex items-start justify-between gap-3 mb-4">
        <div>
          <p className="text-sm font-bold text-slate-800 flex items-center gap-2">
            {user.name || user.email}
            {user.role === 'admin' && (
              <span className="text-[10px] uppercase font-bold text-brand bg-brand/10 px-1.5 py-0.5 rounded">
                Admin
              </span>
            )}
            {!user.is_active && (
              <span className="text-[10px] uppercase font-bold text-slate-500 bg-slate-100 px-1.5 py-0.5 rounded">
                Disabled
              </span>
            )}
            {isSelf && <span className="text-[10px] text-slate-400">(you)</span>}
          </p>
          <p className="text-xs text-slate-400">{user.email}</p>
        </div>
        <div className="flex items-center gap-1.5">
          {!isSelf && (
            <button
              onClick={() =>
                void run(() => updateUser(user.id, { is_active: !user.is_active }))
              }
              disabled={busy}
              className="text-xs font-semibold text-slate-500 hover:text-slate-800 px-2 py-1 rounded border border-slate-200 disabled:opacity-50"
            >
              {user.is_active ? 'Disable' : 'Enable'}
            </button>
          )}
          {!isSelf && (
            <button
              onClick={() => {
                if (confirm(`Delete ${user.email}? This cannot be undone.`))
                  void run(() => deleteUser(user.id));
              }}
              disabled={busy}
              className="text-slate-400 hover:text-red-500 p-1.5 rounded disabled:opacity-50"
              title="Delete user"
            >
              <Trash2 className="w-4 h-4" />
            </button>
          )}
        </div>
      </div>

      {error && (
        <div className="text-xs text-red-600 bg-red-50 border border-red-200 rounded-md px-3 py-2 mb-3">
          {error}
        </div>
      )}

      <RoleAndPermissions
        role={role}
        onRole={setRole}
        permissions={permissions}
        granted={granted}
        onToggle={toggle}
        onGranted={setGranted}
        feeds={feeds}
        feedKeys={feedKeys}
        onFeedKeys={setFeedKeys}
        disabled={isSelf && user.role === 'admin'}
        disabledNote={
          isSelf && user.role === 'admin'
            ? "You can't change your own admin role."
            : undefined
        }
      />

      <div className="flex flex-wrap items-center justify-between gap-2 mt-4">
        <div className="flex items-center gap-2">
          <input
            type="text"
            value={resetPw}
            onChange={(e) => setResetPw(e.target.value)}
            placeholder="New password"
            className="p-2 text-xs border border-slate-200 rounded-md outline-none focus:ring-2 focus:ring-brand-100 w-40"
          />
          <button
            onClick={() =>
              void run(async () => {
                await updateUser(user.id, { password: resetPw });
                setResetPw('');
              })
            }
            disabled={busy || resetPw.length < 8}
            className="text-xs font-semibold text-slate-600 hover:text-brand px-2 py-2 rounded border border-slate-200 disabled:opacity-40"
          >
            Reset password
          </button>
        </div>

        <button
          onClick={() =>
            void run(async () => {
              await updateUser(user.id, {
                role,
                permissions: role === 'admin' ? [] : granted,
              });
              // Feed grants live in their own sub-resource. Skip for an admin: they see
              // every feed and the endpoint refuses grants on an admin account.
              if (role === 'admin') {
                // Promotion clears grants server-side. Mirror that locally or the card
                // stays permanently "dirty" — the card is not remounted on reload, so
                // useState would otherwise keep the pre-promotion selection forever.
                setFeedKeys([]);
              } else {
                await setUserIndications(user.id, feedKeys);
              }
            })
          }
          disabled={busy || !dirty}
          className="flex items-center gap-1.5 bg-brand text-white px-4 py-2 rounded-md text-sm font-bold hover:bg-brand-dark transition-colors disabled:opacity-40"
        >
          {busy && <Loader2 className="w-4 h-4 animate-spin" />} Save changes
        </button>
      </div>
    </div>
  );
}

// ── Section-visibility (view.*) toggle helpers ──────────────────────────────────

const VIEW_PREFIX = 'view.';

/**
 * A section box is checked when the member has that `view.*` key — OR has no
 * `view.*` keys at all (the full-access default shows every section ticked).
 */
function sectionChecked(granted: string[], key: string): boolean {
  const viewKeys = granted.filter((g) => g.startsWith(VIEW_PREFIX));
  return viewKeys.length === 0 || viewKeys.includes(key);
}

/**
 * Toggle one section. Unchecking a section on a full-access member first makes
 * the list explicit (all sections), then drops the one. Re-checking the last
 * missing section collapses back to the clean "no keys = full access" state.
 * A member must keep at least one section, so removing the final one is a no-op.
 */
function toggleSectionKey(
  granted: string[],
  key: string,
  allSectionKeys: string[],
): string[] {
  const editPerms = granted.filter((g) => !g.startsWith(VIEW_PREFIX));
  const viewKeys = granted.filter((g) => g.startsWith(VIEW_PREFIX));
  const current = viewKeys.length === 0 ? [...allSectionKeys] : viewKeys;
  let next = current.includes(key)
    ? current.filter((k) => k !== key)
    : [...current, key];
  if (next.length === 0) return granted; // never hide every section
  if (next.length === allSectionKeys.length) next = []; // all on → full access
  const ordered = allSectionKeys.filter((k) => next.includes(k));
  return [...editPerms, ...ordered];
}

// ── Shared role + permission matrix ────────────────────────────────────────────

function RoleAndPermissions({
  role,
  onRole,
  permissions,
  granted,
  onToggle,
  onGranted,
  feeds = [],
  feedKeys = [],
  onFeedKeys,
  disabled,
  disabledNote,
}: {
  role: 'admin' | 'member';
  onRole: (r: 'admin' | 'member') => void;
  permissions: PermissionInfo[];
  granted: string[];
  onToggle: (key: string) => void;
  onGranted: (next: string[]) => void;
  feeds?: string[];
  feedKeys?: string[];
  onFeedKeys?: (next: string[]) => void;
  disabled?: boolean;
  disabledNote?: string;
}) {
  const editPerms = permissions.filter((p) => p.kind !== 'section');
  const sectionDefs = permissions.filter((p) => p.kind === 'section');
  const allSectionKeys = sectionDefs.map((d) => d.key);
  const activeViewKeys = granted.filter((g) => g.startsWith(VIEW_PREFIX));
  const fullAccess = activeViewKeys.length === 0;
  return (
    <div>
      <div className="flex items-center gap-4 mb-3">
        <span className="text-[11px] font-bold uppercase tracking-wider text-slate-500">
          Role
        </span>
        <label className="flex items-center gap-1.5 text-sm text-slate-700">
          <input
            type="radio"
            checked={role === 'member'}
            onChange={() => onRole('member')}
            disabled={disabled}
          />
          Member
        </label>
        <label className="flex items-center gap-1.5 text-sm text-slate-700">
          <input
            type="radio"
            checked={role === 'admin'}
            onChange={() => onRole('admin')}
            disabled={disabled}
          />
          Admin (full access)
        </label>
        {disabledNote && (
          <span className="text-[11px] text-slate-400">{disabledNote}</span>
        )}
      </div>

      {role === 'member' ? (
        <div className="space-y-3">
          {/* Feed access — which indications this member can read. Empty = every feed. */}
          {onFeedKeys && feeds.length > 0 && (
            <div className="bg-slate-50 border border-slate-100 rounded-lg p-3">
              <div className="flex items-center justify-between mb-2">
                <span className="text-[11px] font-bold uppercase tracking-wider text-slate-500">
                  Feed access
                </span>
                <span className="text-[11px] text-slate-400">
                  {feedKeys.length === 0
                    ? 'All feeds'
                    : `${feedKeys.length} of ${feeds.length} feeds`}
                </span>
              </div>
              <div className="flex items-center gap-4 mb-2">
                <label className="flex items-center gap-1.5 text-sm text-slate-700 cursor-pointer">
                  <input
                    type="radio"
                    checked={feedKeys.length === 0}
                    onChange={() => onFeedKeys([])}
                    disabled={disabled}
                    className="accent-brand"
                  />
                  All feeds
                </label>
                <label className="flex items-center gap-1.5 text-sm text-slate-700 cursor-pointer">
                  <input
                    type="radio"
                    checked={feedKeys.length > 0}
                    // Selecting "only these" with nothing ticked would mean "no feeds",
                    // which is never what an admin means — seed it with the first feed.
                    onChange={() => onFeedKeys(feedKeys.length ? feedKeys : [feeds[0]])}
                    disabled={disabled}
                    className="accent-brand"
                  />
                  Only selected feeds
                </label>
              </div>
              {feedKeys.length > 0 && (
                <div className="grid grid-cols-2 sm:grid-cols-4 gap-x-4 gap-y-1.5 pt-1 border-t border-slate-200">
                  {/* Show the union of live feeds and whatever is actually granted. A feed
                      that was later disabled or deprecated drops out of `feeds` but the
                      grant survives in the DB — rendering only `feeds` made that grant
                      invisible AND unremovable, and left the card permanently dirty. */}
                  {[...feeds, ...feedKeys.filter((k) => !feeds.includes(k))].map((key) => {
                    const on = feedKeys.includes(key);
                    const retired = !feeds.includes(key);
                    // A restricted member must keep at least one feed, so the last ticked
                    // box cannot be unticked — use "All feeds" to clear. A retired feed is
                    // always removable, or a grant on a deleted indication would be a trap.
                    const isLast = on && feedKeys.length === 1 && !retired;
                    return (
                      <label
                        key={key}
                        className={`flex items-center gap-2 text-sm cursor-pointer ${
                          isLast || retired ? 'text-slate-400' : 'text-slate-700'
                        }`}
                        title={
                          retired
                            ? 'This feed is no longer active — untick to remove the grant'
                            : isLast
                              ? 'Pick "All feeds" to remove the last one'
                              : undefined
                        }
                      >
                        <input
                          type="checkbox"
                          checked={on}
                          onChange={() =>
                            onFeedKeys(
                              on ? feedKeys.filter((k) => k !== key) : [...feedKeys, key],
                            )
                          }
                          disabled={disabled || isLast}
                          className="accent-brand"
                        />
                        {key}
                        {retired && <span className="text-[10px] text-slate-400">(retired)</span>}
                      </label>
                    );
                  })}
                </div>
              )}
              <p className="text-[11px] text-slate-400 mt-2">
                Controls which indications this member can open — feeds, articles, trials
                and catalysts. Everything else stays hidden.
              </p>
            </div>
          )}

          {/* Section access — which top-nav tabs this member can see. */}
          {sectionDefs.length > 0 && (
            <div className="bg-slate-50 border border-slate-100 rounded-lg p-3">
              <div className="flex items-center justify-between mb-2">
                <span className="text-[11px] font-bold uppercase tracking-wider text-slate-500">
                  Section access
                </span>
                <span className="text-[11px] text-slate-400">
                  {fullAccess
                    ? 'Full access — every section visible'
                    : `Restricted to ${activeViewKeys.length} section${activeViewKeys.length === 1 ? '' : 's'}`}
                </span>
              </div>
              <div className="grid grid-cols-2 sm:grid-cols-4 gap-x-4 gap-y-1.5">
                {sectionDefs.map((s) => (
                  <label
                    key={s.key}
                    className="flex items-center gap-2 text-sm text-slate-700 cursor-pointer"
                  >
                    <input
                      type="checkbox"
                      checked={sectionChecked(granted, s.key)}
                      onChange={() =>
                        onGranted(toggleSectionKey(granted, s.key, allSectionKeys))
                      }
                      disabled={disabled}
                      className="accent-brand"
                    />
                    {s.label}
                  </label>
                ))}
              </div>
              <p className="text-[11px] text-slate-400 mt-2">
                Leave all ticked for full access. Untick sections to hide them —
                e.g. tick only News so this member sees just the News tab.
              </p>
            </div>
          )}

          {/* Edit permissions — extra config powers (members have none by default). */}
          {editPerms.length > 0 && (
            <div>
              <span className="text-[11px] font-bold uppercase tracking-wider text-slate-500">
                Permissions
              </span>
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-x-6 gap-y-1.5 bg-slate-50 border border-slate-100 rounded-lg p-3 mt-1">
                {editPerms.map((p) => (
                  <label
                    key={p.key}
                    className="flex items-center gap-2 text-sm text-slate-700 cursor-pointer"
                  >
                    <input
                      type="checkbox"
                      checked={granted.includes(p.key)}
                      onChange={() => onToggle(p.key)}
                      disabled={disabled}
                      className="accent-brand"
                    />
                    {p.label}
                  </label>
                ))}
              </div>
            </div>
          )}
        </div>
      ) : (
        <p className="text-xs text-slate-400 bg-slate-50 border border-slate-100 rounded-lg p-3">
          Admins can change every setting, see every section, and manage team members.
        </p>
      )}
    </div>
  );
}

const inputCls =
  'w-full p-2 text-sm border border-slate-200 rounded-md outline-none focus:ring-2 focus:ring-brand-100 focus:border-brand';

function Field({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div>
      <label className="block text-[11px] font-bold uppercase tracking-wider text-slate-500 mb-1">
        {label}
      </label>
      {children}
    </div>
  );
}
