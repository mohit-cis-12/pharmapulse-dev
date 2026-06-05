// Alerts screen — every alert the pipeline has generated, across all statuses.
import { useCallback, useEffect, useState } from 'react';
import { RefreshCw } from 'lucide-react';
import { Alert, AlertStatus, AlertType, Paginated, api } from '../api';
import {
  EmptyState, ErrorBanner, Pagination, SectionCard, Spinner, StatusBadge,
  Tag, fmtDate,
} from '../components';

const PAGE = 25;

export function AlertsView() {
  const [data, setData] = useState<Paginated<Alert> | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [offset, setOffset] = useState(0);
  const [status, setStatus] = useState<AlertStatus | ''>('');
  const [type, setType] = useState<AlertType | ''>('');

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      setData(await api.listAlerts({
        status: status || undefined,
        alert_type: type || undefined,
        limit: PAGE,
        offset,
      }));
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Failed to load alerts');
    } finally {
      setLoading(false);
    }
  }, [status, type, offset]);

  useEffect(() => { load(); }, [load]);

  return (
    <div className="flex flex-col gap-6">
      <div className="flex items-center justify-between">
        <div>
          <h2 className="text-xl font-bold text-slate-800 tracking-tight">Alerts</h2>
          <p className="text-sm text-slate-400">
            {data ? `${data.total} alerts` : 'Loading…'} · generated competitive-intelligence alerts
          </p>
        </div>
        <button
          onClick={load}
          className="flex items-center gap-2 px-3 py-2 text-xs font-semibold rounded-lg border border-slate-200 text-slate-600 hover:bg-white"
        >
          <RefreshCw className={`w-3.5 h-3.5 ${loading ? 'animate-spin' : ''}`} />
          Refresh
        </button>
      </div>

      <SectionCard
        title="Alert Log"
        actions={
          <div className="flex flex-wrap gap-2">
            <Select value={status} onChange={(v) => { setStatus(v as AlertStatus | ''); setOffset(0); }}
              options={['', 'pending_review', 'approved', 'rejected', 'sent', 'failed']}
              placeholder="All statuses" />
            <Select value={type} onChange={(v) => { setType(v as AlertType | ''); setOffset(0); }}
              options={['', 'real_time', 'newsletter', 'digest']}
              placeholder="All types" />
          </div>
        }
      >
        {error && <div className="p-6"><ErrorBanner message={error} /></div>}
        {loading && !data ? (
          <Spinner label="Loading alerts…" />
        ) : data && data.items.length === 0 ? (
          <EmptyState
            title="No alerts yet"
            hint="Alerts are created when an enriched article scores above the priority threshold."
          />
        ) : data ? (
          <>
            <div className="divide-y divide-slate-50">
              {data.items.map((a) => (
                <div key={a.id} className="px-6 py-3 flex items-center gap-4">
                  <div className="flex-1 min-w-0">
                    <p className="font-semibold text-slate-700 text-sm leading-tight line-clamp-1">
                      {a.subject || '(no subject)'}
                    </p>
                    {a.body_text && (
                      <p className="text-[11px] text-slate-400 line-clamp-1">{a.body_text}</p>
                    )}
                  </div>
                  {a.alert_type && <Tag>{a.alert_type}</Tag>}
                  {a.confidence_threshold_passed && <Tag>confident</Tag>}
                  <StatusBadge value={a.status} />
                  <span className="text-[11px] text-slate-400 w-24 text-right shrink-0">
                    {fmtDate(a.created_at)}
                  </span>
                </div>
              ))}
            </div>
            <Pagination total={data.total} limit={PAGE} offset={offset} onChange={setOffset} />
          </>
        ) : null}
      </SectionCard>
    </div>
  );
}

function Select({
  value, onChange, options, placeholder,
}: {
  value: string;
  onChange: (v: string) => void;
  options: string[];
  placeholder: string;
}) {
  return (
    <select
      value={value}
      onChange={(e) => onChange(e.target.value)}
      className="text-xs border border-slate-200 rounded-lg px-2.5 py-1.5 text-slate-600 bg-white outline-none focus:border-pharma-accent"
    >
      {options.map((o) => (
        <option key={o} value={o}>{o === '' ? placeholder : o.replace(/_/g, ' ')}</option>
      ))}
    </select>
  );
}
