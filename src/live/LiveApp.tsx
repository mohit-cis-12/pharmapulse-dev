// CI Scientists Live — the extension shell (DOCS 10 §2). Internal view state
// machine (house no-router style, like NewsApp): calendar | event | studio |
// processing | review.
import { useEffect, useState } from 'react';
import { AlertTriangle } from 'lucide-react';
import { liveApi, type LiveConfig, type LiveEvent } from './api';
import { CalendarPage } from './CalendarPage';
import { EventPage } from './EventPage';
import { StudioPage } from './StudioPage';
import { ProcessingPage } from './ProcessingPage';
import { ReviewPage } from './ReviewPage';

type View =
  | { name: 'calendar' }
  | { name: 'event'; id: string }
  | { name: 'studio'; event: LiveEvent }
  | { name: 'processing'; id: string }
  | { name: 'review'; id: string };

export function LiveApp() {
  const [config, setConfig] = useState<LiveConfig | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [view, setView] = useState<View>({ name: 'calendar' });

  useEffect(() => {
    liveApi.config()
      .then(setConfig)
      .catch((e) => setError(e instanceof Error ? e.message : 'Failed to load Live config'));
  }, []);

  if (error) {
    return (
      <div className="flex-1 min-h-0 overflow-y-auto bg-surface-raised">
        <div className="max-w-lg mx-auto w-full p-12 text-center">
          <AlertTriangle className="w-10 h-10 text-amber-400 mx-auto mb-4" />
          <h2 className="text-lg font-bold text-text-primary mb-1">CI Scientists Live is unavailable</h2>
          <p className="text-body text-text-secondary">{error}</p>
        </div>
      </div>
    );
  }
  if (!config) {
    return (
      <div className="flex-1 flex items-center justify-center text-text-muted text-sm">Loading CI Scientists Live…</div>
    );
  }

  if (view.name === 'studio') {
    return <StudioPage event={view.event} onExit={() => setView({ name: 'event', id: view.event.id })} />;
  }
  if (view.name === 'processing') {
    return (
      <ProcessingPage
        eventId={view.id}
        onBack={() => setView({ name: 'event', id: view.id })}
        onReady={() => setView({ name: 'review', id: view.id })}
      />
    );
  }
  if (view.name === 'review') {
    return (
      <ReviewPage
        config={config}
        eventId={view.id}
        onBack={() => setView({ name: 'event', id: view.id })}
        onShipped={() => { /* stay on review; event/list reload on their own mount */ }}
      />
    );
  }
  if (view.name === 'event') {
    return (
      <EventPage
        config={config}
        eventId={view.id}
        onBack={() => setView({ name: 'calendar' })}
        onChanged={() => { /* list reloads on its own mount */ }}
        onGoLive={(ev) => setView({ name: 'studio', event: ev })}
        onOpenProcessing={(id) => setView({ name: 'processing', id })}
        onOpenReview={(id) => setView({ name: 'review', id })}
      />
    );
  }
  return <CalendarPage config={config} onOpenEvent={(id) => setView({ name: 'event', id })} />;
}
