export const ICONS = {
  penguin: `<svg viewBox="0 0 24 24" width="16" height="16">
    <ellipse cx="12" cy="14.2" rx="6.2" ry="6.6" fill="#182334" stroke="#fff" stroke-width="1"/>
    <ellipse cx="12" cy="15" rx="4" ry="4.5" fill="#fff"/>
    <circle cx="12" cy="8.2" r="5" fill="#182334" stroke="#fff" stroke-width="1"/>
    <ellipse cx="12" cy="9" rx="3.4" ry="2.8" fill="#fff"/>
    <circle cx="10.7" cy="8.3" r="0.8" fill="#0d1724"/>
    <circle cx="13.3" cy="8.3" r="0.8" fill="#0d1724"/>
    <path d="M10.2 10 Q12 9 13.8 10 Q12 11.7 10.2 10Z" fill="#ffb300"/>
    <path d="M7.5 11.8 Q12 13.8 16.5 11.8" stroke="#e53935" stroke-width="2" fill="none" stroke-linecap="round"/>
  </svg>`,
  weather: `<svg viewBox="0 0 48 48" width="42" height="42">
    <defs>
      <radialGradient id="sunG" cx="40%" cy="35%" r="60%">
        <stop offset="0%" stop-color="#fff8b0"/>
        <stop offset="55%" stop-color="#ffd034"/>
        <stop offset="100%" stop-color="#f39200"/>
      </radialGradient>
      <linearGradient id="cloudG" x1="0" y1="0" x2="0" y2="1">
        <stop offset="0%" stop-color="#ffffff"/>
        <stop offset="65%" stop-color="#e3f3ff"/>
        <stop offset="100%" stop-color="#b5daf8"/>
      </linearGradient>
    </defs>
    <circle cx="29" cy="17" r="10.5" fill="url(#sunG)" stroke="#e08900" stroke-width="1"/>
    <g stroke="#ffe270" stroke-width="2" stroke-linecap="round">
      <line x1="29" y1="2.5" x2="29" y2="5"/>
      <line x1="40" y1="6.5" x2="38" y2="8.5"/>
      <line x1="44" y1="17" x2="41.5" y2="17"/>
      <line x1="18" y1="6.5" x2="20" y2="8.5"/>
    </g>
    <path d="M13 35 C7.8 35 6 31 6 28 C6 24.4 8.8 21.8 12.2 21.8 C13.2 17.8 16.7 15.2 20.8 15.2 C25.6 15.2 29.2 18.6 29.8 23.2 C33.5 23.4 36.2 26 36.2 29.3 C36.2 32.7 33.4 35 29.8 35 Z"
      fill="url(#cloudG)" stroke="#7cb4de" stroke-width="1.2"/>
  </svg>`,
  vipStar: `<svg viewBox="0 0 16 16" width="12" height="12"><path d="M8 1.5l1.95 3.95 4.35.63-3.15 3.07.74 4.33L8 11.44 4.11 13.48l.74-4.33L1.7 6.08l4.35-.63z" fill="#ffca28" stroke="#c97b00" stroke-width="1"/></svg>`,
  search: `<svg viewBox="0 0 16 16" width="13" height="13" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"><circle cx="7" cy="7" r="4.5"/><path d="M10.5 10.5L14 14"/></svg>`,
  stripContacts: `<svg viewBox="0 0 24 24" width="18" height="18"><circle cx="12" cy="8" r="4" fill="#ffb74d" stroke="#8d4e00" stroke-width="1.2"/><path d="M5 19c0-3.8 3.2-6 7-6s7 2.2 7 6z" fill="#2b95e6" stroke="#0d4a80" stroke-width="1.2"/></svg>`,
  stripFolderPlus: `<svg viewBox="0 0 24 24" width="18" height="18"><path d="M3 6h6l2 2h10v11H3z" fill="#ffd966" stroke="#9e6d00" stroke-width="1.2" stroke-linejoin="round"/><path d="M12 10.5v5M9.5 13h5" stroke="#1864ab" stroke-width="2" stroke-linecap="round"/></svg>`,
  stripAddFriend: `<svg viewBox="0 0 24 24" width="18" height="18"><circle cx="10" cy="8" r="3.6" fill="#7bd3ff" stroke="#11558c" stroke-width="1.2"/><path d="M3.5 19c0-3.4 2.8-5.4 6.5-5.4s6.5 2 6.5 5.4z" fill="#3da5f0" stroke="#11558c" stroke-width="1.2"/><circle cx="18" cy="15.5" r="4.5" fill="#40c057" stroke="#1b6e2c" stroke-width="1.1"/><path d="M18 13.3v4.4M15.8 15.5h4.4" stroke="#fff" stroke-width="1.6" stroke-linecap="round"/></svg>`,
  stripSync: `<svg viewBox="0 0 24 24" width="18" height="18" fill="none"><path d="M4.5 12a7.5 7.5 0 0 1 13-5.1L19.5 9" stroke="#1261a0" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"/><path d="M19.5 4.8V9h-4.2" stroke="#1261a0" stroke-width="2.1" stroke-linecap="round" stroke-linejoin="round"/><path d="M19.5 12a7.5 7.5 0 0 1-13 5.1L4.5 15" stroke="#22a148" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"/><path d="M4.5 19.2V15h4.2" stroke="#22a148" stroke-width="2.1" stroke-linecap="round" stroke-linejoin="round"/></svg>`,
  stripImport: `<svg viewBox="0 0 24 24" width="18" height="18"><path d="M3 7h6.5l2 2H21v10.5H3z" fill="#bfe8ff" stroke="#145891" stroke-width="1.3" stroke-linejoin="round"/><path d="M12 10.2v5.6M9.4 13.4L12 16l2.6-2.6" stroke="#19873b" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" fill="none"/></svg>`,
  stripSettings: `<svg viewBox="0 0 24 24" width="18" height="18"><circle cx="12" cy="12" r="7.5" fill="#b8ddf7" stroke="#1c5c94" stroke-width="1.5"/><circle cx="12" cy="12" r="3" fill="#fff" stroke="#1c5c94" stroke-width="1.5"/><path d="M12 2.5v2.5M12 19v2.5M2.5 12H5M19 12h2.5M5.3 5.3L7 7M17 17l1.7 1.7M18.7 5.3L17 7M7 17l-1.7 1.7" stroke="#1c5c94" stroke-width="1.8" stroke-linecap="round"/></svg>`,
  stripUpgrade: `<svg viewBox="0 0 24 24" width="18" height="18"><path d="M12 3l2.6 5.2 5.8.8-4.2 4.1 1 5.7-5.2-2.7-5.2 2.7 1-5.7-4.2-4.1 5.8-.8z" fill="#ffca28" stroke="#b36b00" stroke-width="1.2" stroke-linejoin="round"/><path d="M12 8.5v6M9.5 11L12 8.5l2.5 2.5" stroke="#fff" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"/></svg>`,
  stripExport: `<svg viewBox="0 0 24 24" width="18" height="18"><path d="M5 3h10l4 4v14H5z" fill="#f8fbff" stroke="#1e5e96" stroke-width="1.3"/><path d="M15 3v4h4" fill="#cde8fc" stroke="#1e5e96" stroke-width="1.2"/><path d="M8 11h8M8 14.5h8M8 18h5" stroke="#4287bf" stroke-width="1.5" stroke-linecap="round"/></svg>`,
  stripAvatar: `<svg viewBox="0 0 24 24" width="18" height="18"><rect x="3" y="4" width="18" height="16" rx="2" fill="#e8f5ff" stroke="#1d5f99" stroke-width="1.3"/><circle cx="9" cy="10" r="2.2" fill="#ffca28" stroke="#c97b00" stroke-width="0.9"/><path d="M4.5 18l4.5-4.5 3.5 3 3-3.5 4 5z" fill="#4aa7e8" stroke="#1f6ca6" stroke-width="1" stroke-linejoin="round"/></svg>`,
  stripPersona: `<svg viewBox="0 0 24 24" width="18" height="18"><path d="M12 2.5l2.1 5.6 5.6 2.1-5.6 2.1-2.1 5.6-2.1-5.6-5.6-2.1 5.6-2.1z" fill="#e879f9" stroke="#7e22ce" stroke-width="1.1"/><circle cx="18.5" cy="17.5" r="2" fill="#fde047" stroke="#ca8a04" stroke-width="1"/></svg>`,
  tbNew: `<svg viewBox="0 0 24 24" width="20" height="20"><rect x="3" y="4" width="18" height="14" rx="3" fill="#63bfff" stroke="#13538a" stroke-width="1.3"/><path d="M8 18l-2 3 5-3" fill="#63bfff" stroke="#13538a" stroke-width="1.2" stroke-linejoin="round"/><path d="M12 8v6M9 11h6" stroke="#fff" stroke-width="2" stroke-linecap="round"/></svg>`,
  tbImport: `<svg viewBox="0 0 24 24" width="20" height="20"><path d="M3 6.5h6.5l2 2H21V19H3z" fill="#bfe8ff" stroke="#145891" stroke-width="1.3" stroke-linejoin="round"/><path d="M12 9.5v6M9.3 13l2.7 2.8L14.7 13" stroke="#19873b" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" fill="none"/></svg>`,
  tbRefresh: `<svg viewBox="0 0 24 24" width="20" height="20" fill="none"><path d="M5 12a7 7 0 0 1 12.1-4.8L19 9" stroke="#155d99" stroke-width="2.1" stroke-linecap="round" stroke-linejoin="round"/><path d="M19 5v4h-4" stroke="#155d99" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/><path d="M19 12a7 7 0 0 1-12.1 4.8L5 15" stroke="#22a148" stroke-width="2.1" stroke-linecap="round" stroke-linejoin="round"/><path d="M5 19v-4h4" stroke="#22a148" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/></svg>`,
  tbExport: `<svg viewBox="0 0 24 24" width="20" height="20"><path d="M4 5h16v14H4z" fill="#ffd966" stroke="#9e6d00" stroke-width="1.3"/><path d="M12 9v6M9.5 12.5L12 15l2.5-2.5" stroke="#14568e" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"/></svg>`,
  tbClear: `<svg viewBox="0 0 24 24" width="20" height="20"><path d="M5 17h14l-1.5 3h-11z" fill="#ff9f43" stroke="#9c4a00" stroke-width="1.2"/><path d="M12 4v10M8 13h8" stroke="#1c619c" stroke-width="2" stroke-linecap="round"/><path d="M7 17l1.5-4h7l1.5 4z" fill="#ffe082" stroke="#9e6d00" stroke-width="1.1"/></svg>`,
  tbPersona: `<svg viewBox="0 0 24 24" width="20" height="20"><circle cx="12" cy="8.5" r="4" fill="#ffbe76" stroke="#9c4a00" stroke-width="1.2"/><path d="M4.5 20c.5-4.2 3.8-6.5 7.5-6.5s7 2.3 7.5 6.5z" fill="#3498db" stroke="#114b7a" stroke-width="1.2"/></svg>`,
  tbSettings: `<svg viewBox="0 0 24 24" width="20" height="20"><circle cx="12" cy="12" r="7" fill="#c7e6fd" stroke="#185991" stroke-width="1.5"/><circle cx="12" cy="12" r="2.7" fill="#fff" stroke="#185991" stroke-width="1.4"/><path d="M12 3v2M12 19v2M3 12h2M19 12h2M5.6 5.6L7 7M17 17l1.4 1.4M18.4 5.6L17 7M7 17l-1.4 1.4" stroke="#185991" stroke-width="1.8" stroke-linecap="round"/></svg>`,
  badgeGold: `<svg viewBox="0 0 14 14" width="13" height="13"><polygon points="7,1 9,5 13,5.5 10,8.5 10.8,12.8 7,10.7 3.2,12.8 4,8.5 1,5.5 5,5" fill="#ffd43b" stroke="#b06a00" stroke-width="0.9"/></svg>`,
  badgeVip: `<svg viewBox="0 0 14 14" width="13" height="13"><polygon points="7,1.5 12.5,5.5 7,12.5 1.5,5.5" fill="#ff4d4f" stroke="#991b1b" stroke-width="0.9"/></svg>`,
  badgeMail: `<svg viewBox="0 0 14 14" width="13" height="13"><rect x="1.5" y="3" width="11" height="8" rx="1" fill="#74c0fc" stroke="#1864ab" stroke-width="0.9"/><path d="M2 3.5l5 4 5-4" fill="none" stroke="#1864ab" stroke-width="0.9"/></svg>`,
  badgeMusic: `<svg viewBox="0 0 14 14" width="13" height="13"><path d="M5 10.5V3.5l6-1.5v7" fill="none" stroke="#1c7ed6" stroke-width="1.3"/><circle cx="3.8" cy="10.8" r="1.7" fill="#339af0"/><circle cx="9.8" cy="9.3" r="1.7" fill="#339af0"/></svg>`,
  badgeAi: `<svg viewBox="0 0 14 14" width="13" height="13"><circle cx="7" cy="7" r="5.5" fill="#40c057" stroke="#1b6e2c" stroke-width="0.9"/><text x="7" y="9.8" text-anchor="middle" font-size="7" font-weight="bold" fill="#fff">AI</text></svg>`,
};
