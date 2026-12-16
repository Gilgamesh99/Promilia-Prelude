const paths = {
  plus: '<path d="M12 5v14M5 12h14"/>',
  tools: '<rect x="3" y="3" width="7" height="7" rx="2"/><rect x="3" y="14" width="7" height="7" rx="2"/><rect x="14" y="14" width="7" height="7" rx="2"/><path d="m17.5 2 1.4 3.1L22 6.5l-3.1 1.4-1.4 3.1-1.4-3.1L13 6.5l3.1-1.4z"/>',
  home: '<path d="m3 10 8-6.8a1.55 1.55 0 0 1 2 0l8 6.8"/><path d="M5.5 9.1v10a1.4 1.4 0 0 0 1.4 1.4H10v-6h4v6h3.1a1.4 1.4 0 0 0 1.4-1.4v-10"/>',
  news: '<path d="M5 4.5h12.4a1 1 0 0 1 1 1V19a1.6 1.6 0 0 1-1.6 1.6H6.3a2 2 0 0 1-2-2V5.2a.7.7 0 0 1 .7-.7Z"/><path d="M18.5 8H21v10.6a2 2 0 0 1-2 2h-2M7.5 8h7.7M7.5 16.8h7.7M12.4 11.2h2.8M12.4 13.5h2.8"/><path d="M7.5 11.2h2.6v3H7.5z"/>',
  shots: '<rect x="3" y="5.2" width="18" height="14.8" rx="2.7"/><circle cx="8.1" cy="10" r="1.55"/><path d="m3.6 17.5 4.9-4.2 3.15 2.5 4.25-4.6 4.7 4.9"/>',
  camera: '<path d="M3 9a2 2 0 0 1 2-2h2.4l1.7-2.5h5.8L16.6 7H19a2 2 0 0 1 2 2v8.5a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/><circle cx="12" cy="13" r="3.5"/>',
  sidebar: '<rect x="3" y="4.5" width="18" height="15" rx="2"/><path d="M9 5v14"/>',
  appearance: '<circle cx="12" cy="12" r="8.5"/><path d="M12 3.5a8.5 8.5 0 0 0 0 17Z" fill="currentColor" stroke="none"/>',
  settings: '<path d="M4 6h6m4 0h6M4 12h11m4 0h1M4 18h2m4 0h10"/><circle cx="12" cy="6" r="2.1"/><circle cx="17" cy="12" r="2.1"/><circle cx="8" cy="18" r="2.1"/>',
  accounts: '<circle cx="9.5" cy="8" r="3.3"/><path d="M3.7 19.7v-1.6a5.8 5.8 0 0 1 11.6 0v1.6m.7-14.5a3.2 3.2 0 0 1 0 6m1 2.3c2 .5 3.5 2.2 3.5 4.5v1.7"/>',
  observations: '<path d="m3.2 11.7 11.2-6.3 3 5.2L6.2 17zM14.4 5.4l2.4-1.4 3 5.3-2.4 1.3M3.7 12.5l-1.4.8 2 3.6 1.4-.8M12.7 13.2l.1 2.7m0 0-3 4.7m3-4.7 3.4 4.7"/><path d="m19.2 2 .45 1.1 1.1.45-1.1.45-.45 1.1L18.8 4l-1.1-.45 1.1-.45Z" fill="currentColor" stroke="none"/>',
  events: '<rect x="3.5" y="5.2" width="17" height="15" rx="2.5"/><path d="M7.7 3v4.2M16.3 3v4.2M3.8 9.5h16.4m-8 2.2.9 2 2.1.7-2.1.8-.9 2.1-.9-2.1-2.1-.8 2.1-.7z"/>',
  dust: '<path d="M5.4 12a6.6 6.6 0 0 1 13.2 0M3 13.5h18M5.5 17.2h13M9 20h6M12 2v2M4.5 5.3 6 6.9m12-.1 1.5-1.5"/>',
  folder: '<path d="M3 8.3V6a1.8 1.8 0 0 1 1.8-1.8h4l2 2.6h7.9a2 2 0 0 1 2 2v1M3.2 8.8h16.4a1.4 1.4 0 0 1 1.4 1.6l-1 7.3a2.1 2.1 0 0 1-2.1 1.8H5.7a2 2 0 0 1-2-1.7l-.9-7.6a1.3 1.3 0 0 1 .4-1.4Z"/>',
  archive: '<path d="M4.3 9.2h15.4v10.2H4.3z"/><rect x="3" y="5" width="18" height="4" rx="1.2"/><path d="M9.5 13.1h5"/>',
  map: '<path d="m3.5 5 5.5-1.8 6 2.7 5.5-1.8v14.8l-5.5 1.8-6-2.7-5.5 1.8Zm5.5-1.8V18m6-12.1v14.8"/>',
  compass: '<circle cx="12" cy="12" r="8.6"/><path d="m15.7 8.3-2 5.4-5.4 2 2-5.4Z"/>',
  clock: '<circle cx="12" cy="12" r="8.5"/><path d="M12 6.9v5.6l3.5 2.1"/>',
  calendar: '<rect x="3.5" y="5" width="17" height="15" rx="2.6"/><path d="M7.5 3v4.3M16.5 3v4.3M4 9.5h16M8 13.2h2m3.8 0h2M8 16.6h2"/>',
  user: '<circle cx="12" cy="8.5" r="3.5"/><path d="M5.2 20v-1.8a6.8 6.8 0 0 1 13.6 0V20"/>',
  game: '<path d="M8.1 7.3h7.8c2.4 0 3.9 1.6 4.4 4l1 5.1a2.4 2.4 0 0 1-4 2.1l-2.2-2h-6l-2.2 2a2.4 2.4 0 0 1-4-2.1l1-5.1c.5-2.4 1.9-4 4.2-4Z"/><path d="M7.9 10.1v4M6 12.1h3.9m5.7-.7h.1m2.1 1.8h.1"/>',
  launcher: '<rect x="3" y="4.5" width="18" height="15" rx="2"/><path d="M3.7 8.8h16.6m-6.7 2.9h3v3m-4.6 1.6 4.5-4.5"/>',
  play: '<path d="M7.1 4.8c0-.8.8-1.2 1.5-.8l11 7.1c.6.4.6 1.4 0 1.8L8.6 20c-.7.5-1.5 0-1.5-.8Z" fill="currentColor" stroke="none"/>',
  pause: '<path d="M8 5v14M16 5v14" stroke-width="3"/>',
  down: '<path d="m6.5 9 5.5 5.5L17.5 9"/>',
  arrow: '<path d="M4 12h15m-5.6-5.6L19 12l-5.6 5.6"/>',
  chevron: '<path d="m9 5.5 6.5 6.5L9 18.5"/>', prev: '<path d="m15 5.5-6.5 6.5 6.5 6.5"/>',
  external: '<path d="M13.4 4.5h6v6m-.6-5.4-8.2 8.2M10 6.5H6a1.6 1.6 0 0 0-1.6 1.6v9.8A1.6 1.6 0 0 0 6 19.5h9.8a1.6 1.6 0 0 0 1.6-1.6V14"/>',
  menu: '<path d="M3.5 6h17M3.5 12h17M3.5 18h17"/>', close: '<path d="m6 6 12 12M18 6 6 18"/>',
  refresh: '<path d="M20.2 10A8.4 8.4 0 0 0 5.8 6.4L3.5 9m0-5v5h5M3.8 14a8.4 8.4 0 0 0 14.4 3.6l2.3-2.6m0 5v-5h-5"/>',
  locate: '<circle cx="12" cy="12" r="7.4"/><circle cx="12" cy="12" r="2.5"/><path d="M12 2v3m0 14v3M2 12h3m14 0h3"/>',
  download: '<path d="M12 3.5v11m-4.2-4.2 4.2 4.2 4.2-4.2M4.4 15.2v3.2a1.4 1.4 0 0 0 1.4 1.4h12.4a1.4 1.4 0 0 0 1.4-1.4v-3.2"/>',
  upload: '<path d="M12 15V4m-4.2 4.2L12 4l4.2 4.2M4.4 15.2v3.2a1.4 1.4 0 0 0 1.4 1.4h12.4a1.4 1.4 0 0 0 1.4-1.4v-3.2"/>',
  check: '<path d="m4.5 12.7 4.8 4.8L19.8 7"/>', info: '<circle cx="12" cy="12" r="9"/><path d="M12 11.5v5m0-9.4h.01"/>',
  warning: '<path d="m10.5 4.4-8 13.3a1.8 1.8 0 0 0 1.6 2.8h15.8a1.8 1.8 0 0 0 1.6-2.8l-8-13.3a1.7 1.7 0 0 0-3 0Z"/><path d="M12 9v4.2m0 3.2h.01"/>',
  sparkle: '<path d="m12 1.8 2.5 7.7 7.7 2.5-7.7 2.5-2.5 7.7-2.5-7.7L1.8 12l7.7-2.5Z" fill="currentColor" stroke="none"/>',
  magnify: '<circle cx="10.2" cy="10.2" r="6"/><path d="m15 15 5 5m-9.7-12v4.6M8 10.3h4.6"/>',
  search: '<circle cx="10.2" cy="10.2" r="6.2"/><path d="m15 15 5 5"/>'
};

export function icon(name, size = 20) {
  const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
  svg.setAttribute('viewBox', '0 0 24 24');
  svg.setAttribute('width', size);
  svg.setAttribute('height', size);
  svg.setAttribute('fill', 'none');
  svg.setAttribute('stroke', 'currentColor');
  svg.setAttribute('stroke-width', '1.65');
  svg.setAttribute('stroke-linecap', 'round');
  svg.setAttribute('stroke-linejoin', 'round');
  svg.setAttribute('aria-hidden', 'true');
  svg.setAttribute('focusable', 'false');
  svg.classList.add('ui-icon');
  svg.innerHTML = paths[name] || '';
  return svg;
}
