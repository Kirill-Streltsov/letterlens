/** Logo and illustrations, drawn inline so they work offline and under a strict CSP. */

export function Logo({ size = 30 }: { size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 48 48" aria-hidden="true">
      <rect x="4" y="10" width="32" height="24" rx="3" fill="var(--card)" stroke="var(--ink)" strokeWidth="2.5" />
      <path d="M5 12l15 11 15-11" fill="none" stroke="var(--ink)" strokeWidth="2.5" strokeLinejoin="round" />
      <circle cx="31" cy="29" r="9" fill="var(--marker)" fillOpacity="0.85" stroke="var(--ink)" strokeWidth="2.5" />
      <path d="M37.36 35.36L44 42" stroke="var(--ink)" strokeWidth="3.5" />
      <circle cx="44" cy="42" r="1.75" fill="var(--ink)" />
    </svg>
  );
}

export function EnvelopeArt() {
  return (
    <svg viewBox="0 0 240 170" aria-hidden="true">
      <rect x="18" y="30" width="170" height="118" rx="10" fill="var(--card)" stroke="var(--line)" strokeWidth="3" />
      <path d="M22 36l81 58 81-58" fill="none" stroke="var(--ink-faint)" strokeWidth="3" />
      <rect x="44" y="12" width="120" height="70" rx="6" fill="var(--card)" stroke="var(--ink-soft)" strokeWidth="2" transform="rotate(-6 104 47)" />
      <rect x="58" y="28" width="70" height="8" rx="4" fill="var(--marker)" transform="rotate(-6 104 47)" />
      <rect x="58" y="44" width="88" height="5" rx="2.5" fill="var(--line)" transform="rotate(-6 104 47)" />
      <rect x="58" y="56" width="60" height="5" rx="2.5" fill="var(--line)" transform="rotate(-6 104 47)" />
      <circle cx="178" cy="120" r="30" fill="var(--marker)" fillOpacity="0.7" stroke="var(--ink)" strokeWidth="4" />
      {/* The handle starts on the ring's centre line with a flat end, so it joins the ring
          without poking into the lens; only the far end is rounded. */}
      <path d="M199.2 141.2L222 164" stroke="var(--ink)" strokeWidth="7" />
      <circle cx="222" cy="164" r="3.5" fill="var(--ink)" />
    </svg>
  );
}
