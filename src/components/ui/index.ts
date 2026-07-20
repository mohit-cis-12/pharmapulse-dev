// Barrel for the shared UI primitives (UX overhaul slice A2).
// Import from '<…>/components/ui' — tokens, status accessors and components
// all live behind this one entry point.
export * from './tokens';
export * from './status';
export * from './Button';
export * from './StatusPill';
export * from './Card';
export * from './State';
export * from './Table';
export * from './Tabs';

// Re-exported for discoverability (still live in src/news/components.tsx —
// they migrate here in a later slice).
export { Chip, CategoryTag, ChipSection } from '../../news/components';
