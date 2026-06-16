// Shared Button primitive (UX overhaul slice A2) — replaces the app's 535
// inline button class chains over the coming migration slices. New code should
// use this instead of hand-rolled `className` strings.
import { forwardRef, type ButtonHTMLAttributes, type ReactNode } from 'react';
import { Loader2 } from 'lucide-react';

export type ButtonVariant = 'primary' | 'secondary' | 'ghost' | 'danger';
export type ButtonSize = 'sm' | 'md';

const VARIANT: Record<ButtonVariant, string> = {
  primary: 'bg-brand text-white hover:bg-brand-hover',
  secondary: 'border border-border-subtle bg-surface text-text-secondary hover:text-brand',
  ghost: 'text-text-secondary hover:text-brand hover:bg-surface-raised',
  danger: 'bg-rose-600 text-white hover:bg-rose-700',
};

const SIZE: Record<ButtonSize, string> = {
  sm: 'text-meta px-2.5 py-1 gap-1.5 font-semibold',
  md: 'text-body px-3.5 py-2 gap-2 font-semibold',
};

const SPINNER: Record<ButtonSize, string> = {
  sm: 'w-3 h-3',
  md: 'w-3.5 h-3.5',
};

export interface ButtonProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  variant?: ButtonVariant;
  size?: ButtonSize;
  /** Shows a spinner, sets aria-busy and disables the button. */
  loading?: boolean;
  /** Leading icon slot (hidden while loading — the spinner takes its place). */
  icon?: ReactNode;
}

export const Button = forwardRef<HTMLButtonElement, ButtonProps>(function Button(
  { variant = 'primary', size = 'md', loading = false, icon, disabled, className = '', type = 'button', children, ...rest },
  ref,
) {
  return (
    <button
      ref={ref}
      type={type}
      disabled={disabled || loading}
      aria-busy={loading || undefined}
      className={[
        'inline-flex items-center justify-center rounded-lg transition-colors',
        'focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-brand-200',
        'disabled:opacity-50 disabled:cursor-not-allowed',
        VARIANT[variant],
        SIZE[size],
        className,
      ].join(' ')}
      {...rest}
    >
      {loading ? (
        <Loader2 aria-hidden="true" className={`${SPINNER[size]} animate-spin shrink-0`} />
      ) : (
        icon && <span aria-hidden="true" className="shrink-0 inline-flex items-center">{icon}</span>
      )}
      {children}
    </button>
  );
});
