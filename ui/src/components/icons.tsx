// Small inline icons (no icon library needed).
type Props = { className?: string };

export function Check({ className = "h-4 w-4" }: Props) {
  return (
    <svg className={className} viewBox="0 0 20 20" fill="currentColor" aria-hidden>
      <path fillRule="evenodd" d="M16.7 5.3a1 1 0 0 1 0 1.4l-8 8a1 1 0 0 1-1.4 0l-4-4a1 1 0 1 1 1.4-1.4L8 12.6l7.3-7.3a1 1 0 0 1 1.4 0Z" clipRule="evenodd" />
    </svg>
  );
}

export function Cross({ className = "h-4 w-4" }: Props) {
  return (
    <svg className={className} viewBox="0 0 20 20" fill="currentColor" aria-hidden>
      <path d="M5.3 5.3a1 1 0 0 1 1.4 0L10 8.6l3.3-3.3a1 1 0 1 1 1.4 1.4L11.4 10l3.3 3.3a1 1 0 0 1-1.4 1.4L10 11.4l-3.3 3.3a1 1 0 0 1-1.4-1.4L8.6 10 5.3 6.7a1 1 0 0 1 0-1.4Z" />
    </svg>
  );
}

export function Spinner({ className = "h-4 w-4" }: Props) {
  return (
    <svg className={`${className} animate-spin`} viewBox="0 0 24 24" fill="none" aria-hidden>
      <circle cx="12" cy="12" r="9" stroke="currentColor" strokeOpacity="0.25" strokeWidth="3" />
      <path d="M21 12a9 9 0 0 0-9-9" stroke="currentColor" strokeWidth="3" strokeLinecap="round" />
    </svg>
  );
}

export function Send({ className = "h-4 w-4" }: Props) {
  return (
    <svg className={className} viewBox="0 0 20 20" fill="currentColor" aria-hidden>
      <path d="M3.1 2.6a.75.75 0 0 1 .8-.1l13.5 6.75a.75.75 0 0 1 0 1.34L3.9 17.34a.75.75 0 0 1-1.04-.9L4.7 10 2.86 3.56a.75.75 0 0 1 .24-.96ZM6.1 10.75l-1.3 4.43L14.6 10 4.8 4.82l1.3 4.43h4.15a.75.75 0 0 1 0 1.5H6.1Z" />
    </svg>
  );
}

export function Stop({ className = "h-4 w-4" }: Props) {
  return (
    <svg className={className} viewBox="0 0 20 20" fill="currentColor" aria-hidden>
      <rect x="5" y="5" width="10" height="10" rx="1.5" />
    </svg>
  );
}

export function Database({ className = "h-5 w-5" }: Props) {
  return (
    <svg className={className} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" aria-hidden>
      <ellipse cx="12" cy="5.5" rx="7.5" ry="2.8" />
      <path d="M4.5 5.5v6.5c0 1.5 3.4 2.8 7.5 2.8s7.5-1.3 7.5-2.8V5.5" />
      <path d="M4.5 12v6.5c0 1.5 3.4 2.8 7.5 2.8s7.5-1.3 7.5-2.8V12" />
    </svg>
  );
}

export function Mic({ className = "h-4 w-4" }: Props) {
  return (
    <svg className={className} viewBox="0 0 20 20" fill="currentColor" aria-hidden>
      <path d="M10 2a3 3 0 0 0-3 3v5a3 3 0 1 0 6 0V5a3 3 0 0 0-3-3Z" />
      <path d="M5.5 9.25a.75.75 0 0 0-1.5 0V10a6 6 0 0 0 5.25 5.95v1.55a.75.75 0 0 0 1.5 0v-1.55A6 6 0 0 0 16 10v-.75a.75.75 0 0 0-1.5 0V10a4.5 4.5 0 0 1-9 0v-.75Z" />
    </svg>
  );
}

export function Sun({ className = "h-4 w-4" }: Props) {
  return (
    <svg className={className} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" aria-hidden>
      <circle cx="12" cy="12" r="4" />
      <path d="M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4" />
    </svg>
  );
}

export function Moon({ className = "h-4 w-4" }: Props) {
  return (
    <svg className={className} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden>
      <path d="M21 12.8A9 9 0 1 1 11.2 3a7 7 0 0 0 9.8 9.8Z" />
    </svg>
  );
}

export function ChartBars({ className = "h-4 w-4" }: Props) {
  return (
    <svg className={className} viewBox="0 0 20 20" fill="currentColor" aria-hidden>
      <path d="M3 16.25a.75.75 0 0 1 .75-.75h12.5a.75.75 0 0 1 0 1.5H3.75a.75.75 0 0 1-.75-.75ZM4.5 10.5A1.5 1.5 0 0 1 6 9h.5A1.5 1.5 0 0 1 8 10.5V14H4.5v-3.5ZM8.25 6.5a1.5 1.5 0 0 1 1.5-1.5h.5a1.5 1.5 0 0 1 1.5 1.5V14h-3.5V6.5ZM12 9a1.5 1.5 0 0 1 1.5-1.5h.5A1.5 1.5 0 0 1 15.5 9v5H12V9Z" />
    </svg>
  );
}

export function Alert({ className = "h-4 w-4" }: Props) {
  return (
    <svg className={className} viewBox="0 0 20 20" fill="currentColor" aria-hidden>
      <path fillRule="evenodd" d="M8.48 2.88a1.75 1.75 0 0 1 3.04 0l6.25 11A1.75 1.75 0 0 1 16.25 16.5H3.75a1.75 1.75 0 0 1-1.52-2.62l6.25-11ZM10 6.5a.75.75 0 0 1 .75.75v3.5a.75.75 0 0 1-1.5 0v-3.5A.75.75 0 0 1 10 6.5Zm0 7.75a1 1 0 1 0 0-2 1 1 0 0 0 0 2Z" clipRule="evenodd" />
    </svg>
  );
}

export function TableGrid({ className = "h-4 w-4" }: Props) {
  return (
    <svg className={className} viewBox="0 0 20 20" fill="currentColor" aria-hidden>
      <path fillRule="evenodd" d="M2.5 4.75A2.25 2.25 0 0 1 4.75 2.5h10.5a2.25 2.25 0 0 1 2.25 2.25v10.5a2.25 2.25 0 0 1-2.25 2.25H4.75a2.25 2.25 0 0 1-2.25-2.25V4.75ZM4 8v3h5V8H4Zm6.5 0v3H16V8h-5.5ZM16 12.5h-5.5V16h4.75a.75.75 0 0 0 .75-.75V12.5ZM9 16v-3.5H4v2.75c0 .41.34.75.75.75H9ZM4 6.5h12V4.75a.75.75 0 0 0-.75-.75H4.75a.75.75 0 0 0-.75.75V6.5Z" clipRule="evenodd" />
    </svg>
  );
}

export function Cog({ className = "h-4 w-4" }: Props) {
  return (
    <svg className={className} viewBox="0 0 20 20" fill="currentColor" aria-hidden>
      <path fillRule="evenodd" d="M8.34 1.8A1 1 0 0 1 9.32 1h1.36a1 1 0 0 1 .98.8l.27 1.36c.4.15.78.37 1.13.63l1.31-.45a1 1 0 0 1 1.19.45l.68 1.18a1 1 0 0 1-.21 1.25l-1.04.92a5.6 5.6 0 0 1 0 1.3l1.04.92a1 1 0 0 1 .21 1.25l-.68 1.18a1 1 0 0 1-1.19.45l-1.31-.45c-.35.26-.73.48-1.13.63l-.27 1.36a1 1 0 0 1-.98.8H9.32a1 1 0 0 1-.98-.8l-.27-1.36a5 5 0 0 1-1.13-.63l-1.31.45a1 1 0 0 1-1.19-.45l-.68-1.18a1 1 0 0 1 .21-1.25l1.04-.92a5.6 5.6 0 0 1 0-1.3l-1.04-.92a1 1 0 0 1-.21-1.25l.68-1.18a1 1 0 0 1 1.19-.45l1.31.45c.35-.26.73-.48 1.13-.63l.27-1.36ZM10 10.75a2 2 0 1 0 0-4 2 2 0 0 0 0 4Z" clipRule="evenodd" transform="translate(0 1.25)" />
    </svg>
  );
}

export function ArrowLeft({ className = "h-4 w-4" }: Props) {
  return (
    <svg className={className} viewBox="0 0 20 20" fill="currentColor" aria-hidden>
      <path fillRule="evenodd" d="M17 10a.75.75 0 0 1-.75.75H5.6l3.95 3.95a.75.75 0 1 1-1.06 1.06l-5.25-5.25a.75.75 0 0 1 0-1.06l5.25-5.25a.75.75 0 1 1 1.06 1.06L5.6 9.25h10.65A.75.75 0 0 1 17 10Z" clipRule="evenodd" />
    </svg>
  );
}

export function ListRows({ className = "h-4 w-4" }: Props) {
  return (
    <svg className={className} viewBox="0 0 20 20" fill="currentColor" aria-hidden>
      <path fillRule="evenodd" d="M3 4.75A.75.75 0 0 1 3.75 4h12.5a.75.75 0 0 1 0 1.5H3.75A.75.75 0 0 1 3 4.75Zm0 5A.75.75 0 0 1 3.75 9h12.5a.75.75 0 0 1 0 1.5H3.75A.75.75 0 0 1 3 9.75Zm0 5a.75.75 0 0 1 .75-.75h12.5a.75.75 0 0 1 0 1.5H3.75a.75.75 0 0 1-.75-.75Z" clipRule="evenodd" />
    </svg>
  );
}
