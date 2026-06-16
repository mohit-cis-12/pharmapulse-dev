// Scaling admin hub — tabs the onboarding wizard + config-template admin + scheduling health into one
// view (mounted in the Analysis-Hub nav). The frontend home for the scaling-plan admin/onboarding flows.
import { useState } from 'react';
import ConfigTemplatesAdmin from './ConfigTemplatesAdmin';
import IndicationsAdmin from './IndicationsAdmin';
import OnboardingWizard from './OnboardingWizard';
import SchedulingHealthPanel from './SchedulingHealthPanel';

type Tab = 'onboard' | 'manage' | 'templates' | 'health';

export default function ScalingAdmin() {
  const [tab, setTab] = useState<Tab>('onboard');
  const tabs: { id: Tab; label: string }[] = [
    { id: 'onboard', label: 'Onboard indication' },
    { id: 'manage', label: 'Manage indications' },
    { id: 'templates', label: 'Config templates' },
    { id: 'health', label: 'Scheduling health' },
  ];
  return (
    <div className="bg-white border border-slate-200 rounded-lg shadow-sm">
      <div className="flex gap-1 border-b px-3 pt-3">
        {tabs.map((t) => (
          <button
            key={t.id}
            onClick={() => setTab(t.id)}
            className={`px-3 py-2 text-sm font-medium rounded-t ${tab === t.id ? 'bg-slate-100 text-slate-900' : 'text-slate-500 hover:text-slate-800'}`}
          >
            {t.label}
          </button>
        ))}
      </div>
      {tab === 'onboard' && <OnboardingWizard />}
      {tab === 'manage' && <IndicationsAdmin />}
      {tab === 'templates' && <ConfigTemplatesAdmin />}
      {tab === 'health' && <SchedulingHealthPanel />}
    </div>
  );
}
