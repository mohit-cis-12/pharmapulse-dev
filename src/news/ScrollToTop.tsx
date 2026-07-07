// Floating "back to top" control for the inner-scrolling news pages.
//
// The news pages scroll inside their own `overflow-y-auto` container (not the
// window), so the title / breadcrumb / search at the very top scroll away on a
// long feed. This hook tracks that container's scroll position and exposes a
// smooth scroll-to-top, surfaced as a fixed FAB once the user has scrolled down.
import { useCallback, useEffect, useRef, useState } from 'react';
import { ArrowUp } from 'lucide-react';
import { motion, AnimatePresence } from 'motion/react';

/** Attach `ref` to the scrollable container; `visible` flips true past
 *  `threshold` px of scroll; `scrollToTop` smooth-scrolls it back to 0. */
export function useScrollToTop(threshold = 600) {
  const ref = useRef<HTMLDivElement>(null);
  const [visible, setVisible] = useState(false);

  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    const onScroll = () => setVisible(el.scrollTop > threshold);
    el.addEventListener('scroll', onScroll, { passive: true });
    onScroll(); // sync initial state (e.g. returning to an already-scrolled view)
    return () => el.removeEventListener('scroll', onScroll);
  }, [threshold]);

  const scrollToTop = useCallback(() => {
    ref.current?.scrollTo({ top: 0, behavior: 'smooth' });
  }, []);

  return { ref, visible, scrollToTop };
}

/** The FAB itself — fixed to the bottom-right, fades in/out with scroll state.
 *  `fixed` is viewport-relative here (no transformed ancestor), so it stays put
 *  while the feed scrolls beneath it. */
export function ScrollToTopButton({
  visible, onClick,
}: { visible: boolean; onClick: () => void }) {
  return (
    <AnimatePresence>
      {visible && (
        <motion.button
          initial={{ opacity: 0, y: 12 }}
          animate={{ opacity: 1, y: 0 }}
          exit={{ opacity: 0, y: 12 }}
          transition={{ duration: 0.15 }}
          onClick={onClick}
          aria-label="Back to top"
          title="Back to top"
          className="fixed bottom-6 right-6 z-40 w-11 h-11 rounded-full bg-brand text-white shadow-lg shadow-brand/30 flex items-center justify-center hover:bg-brand-hover transition-colors"
        >
          <ArrowUp className="w-5 h-5" />
        </motion.button>
      )}
    </AnimatePresence>
  );
}
