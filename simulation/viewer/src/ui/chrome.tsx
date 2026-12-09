import type { ReactNode } from "react";

/** 18 px stroke icons (lucide-style geometry, drawn here to keep the bundle small). */
const P: Record<string, ReactNode> = {
  fit: <><path d="M4 9V4h5M15 4h5v5M20 15v5h-5M9 20H4v-5" /><rect x="8.5" y="8.5" width="7" height="7" rx="1" /></>,
  labels: <><path d="M3 7.5V4h3.5L17 14.5 13.5 18 3 7.5Z" /><circle cx="6.5" cy="7" r="1" /><path d="M14 4h6v6" /></>,
  camera: <><path d="M4 8h3l2-3h6l2 3h3v11H4Z" /><circle cx="12" cy="13" r="3.5" /></>,
  info: <><circle cx="12" cy="12" r="8.5" /><path d="M12 11v5M12 7.6v.4" /></>,
  sun: <><circle cx="12" cy="12" r="4" /><path d="M12 2.5v2M12 19.5v2M2.5 12h2M19.5 12h2M5.3 5.3l1.4 1.4M17.3 17.3l1.4 1.4M5.3 18.7l1.4-1.4M17.3 6.7l1.4-1.4" /></>,
  moon: <path d="M19 14.5A7.5 7.5 0 0 1 9.5 5a7.5 7.5 0 1 0 9.5 9.5Z" />,
  upload: <><path d="M12 15V4M7.5 8.5 12 4l4.5 4.5" /><path d="M4 15v5h16v-5" /></>,
  tree: <><rect x="3.5" y="3.5" width="6" height="5" rx="1" /><rect x="14.5" y="10" width="6" height="4.5" rx="1" /><rect x="14.5" y="16.5" width="6" height="4" rx="1" /><path d="M6.5 8.5v10h8M6.5 12.2h8" /></>,
  search: <><circle cx="11" cy="11" r="6" /><path d="m20 20-4.5-4.5" /></>,
  chevron: <path d="m9 6 6 6-6 6" />,
  down: <path d="m6 9 6 6 6-6" />,
  expand: <path d="M14 4h6v6M10 20H4v-6M20 4l-7 7M4 20l7-7" />,
  close: <path d="M6 6l12 12M18 6 6 18" />,
  menu: <path d="M4 7h16M4 12h16M4 17h16" />,
  confidence: <><path d="M12 3.5 19.5 6v5.5c0 4.4-3.1 7.9-7.5 9-4.4-1.1-7.5-4.6-7.5-9V6Z" /><path d="M12 8v4.5M12 15.6v.4" /></>,
  drawings: <><rect x="4" y="3.5" width="13" height="16" rx="1.5" /><path d="M8 8h6M8 11.5h6M8 15h3.5" /><path d="M20 7.5v13H8.5" /></>,
  pencil: <><path d="M4 20h4L19 9l-4-4L4 16Z" /><path d="m13.5 6.5 4 4" /></>,
  download: <><path d="M12 4v11M7.5 10.5 12 15l4.5-4.5" /><path d="M4 15v5h16v-5" /></>,
  trash: <><path d="M4.5 7h15M9.5 7V4.5h5V7M6.5 7l1 13h9l1-13" /><path d="M10.5 11v5.5M13.5 11v5.5" /></>,
  retry: <><path d="M19.5 12a7.5 7.5 0 1 1-2.2-5.3" /><path d="M19.5 4.5v4h-4" /></>,
  pdf: <><path d="M6 3.5h8l4.5 4.5v12.5H6Z" /><path d="M14 3.5V8h4.5" /><path d="M9 13.5h6M9 16.5h4" /></>,
  undo: <><path d="M9 7 4.5 11.5 9 16" /><path d="M4.5 11.5H14a5.5 5.5 0 0 1 0 11h-2" /></>,
};
export function Icon({ name, size = 18 }: { name: keyof typeof P | string; size?: number }) {
  return <svg className="ic" width={size} height={size} viewBox="0 0 24 24" aria-hidden>{P[name]}</svg>;
}

export function IconButton({ icon, label, onClick, on, kbd }: { icon: string; label: string; onClick: () => void; on?: boolean; kbd?: string }) {
  return (
    <button className={`icon-btn${on ? " on" : ""}`} onClick={onClick} title={kbd ? `${label} (${kbd})` : label} aria-label={label} aria-pressed={on}>
      <Icon name={icon} />
    </button>
  );
}

export function Logo() {
  return (
    <svg className="logo" viewBox="0 0 32 32" aria-hidden>
      <path d="M16 2.5 L27.7 9.25 V22.75 L16 29.5 L4.3 22.75 V9.25 Z" className="logo-hex" />
      <circle cx="16" cy="16" r="4.2" className="logo-core" />
      <path d="M16 11.8 V6.5 M19.6 18.1 L24.2 20.8 M12.4 18.1 L7.8 20.8" className="logo-spoke" />
    </svg>
  );
}
