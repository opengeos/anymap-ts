/**
 * Interactive indoor floor-level switcher control.
 */

export interface IndoorControlOptions {
  floors: Array<string | number>;
  activeFloor?: string | number;
  title?: string;
  position?: 'top-left' | 'top-right' | 'bottom-left' | 'bottom-right';
  onFloorChange: (floor: string | number) => void;
}

export interface IndoorControlHandle {
  element: HTMLElement;
  setActiveFloor: (floor: string | number) => void;
  getActiveFloor: () => string | number;
  destroy: () => void;
}

export function createIndoorControl(options: IndoorControlOptions): IndoorControlHandle {
  const floors = options.floors.length > 0 ? [...options.floors] : [1];
  let active: string | number =
    options.activeFloor !== undefined && floors.includes(options.activeFloor)
      ? options.activeFloor
      : floors[0];

  const pos = options.position || 'top-right';
  const posCss =
    pos === 'top-left'
      ? 'top:12px;left:12px;'
      : pos === 'bottom-left'
        ? 'bottom:16px;left:12px;'
        : pos === 'bottom-right'
          ? 'bottom:16px;right:12px;'
          : 'top:12px;right:52px;';

  const root = document.createElement('div');
  root.className = 'anymap-indoor-control';
  root.style.cssText = [
    'position:absolute',
    posCss,
    'z-index:998',
    'display:flex',
    'flex-direction:column',
    'gap:4px',
    'background:rgba(15,23,42,0.92)',
    'color:#f1f5f9',
    'border:1px solid rgba(148,163,184,0.35)',
    'border-radius:10px',
    'padding:6px',
    'box-shadow:0 6px 18px rgba(0,0,0,0.3)',
    'font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif',
    'font-size:11px',
    'pointer-events:auto',
  ].join(';');

  if (options.title) {
    const label = document.createElement('div');
    label.style.cssText = 'text-align:center;font-weight:600;font-size:10px;color:#94a3b8;padding:0 2px 2px;';
    label.textContent = options.title;
    root.appendChild(label);
  }

  const buttons = new Map<string | number, HTMLButtonElement>();

  const updateStyles = (): void => {
    for (const [fl, btn] of buttons.entries()) {
      const isSelected = fl === active;
      btn.setAttribute('aria-pressed', String(isSelected));
      btn.style.background = isSelected ? '#2563eb' : 'rgba(51,65,85,0.7)';
      btn.style.color = isSelected ? '#ffffff' : '#cbd5e1';
      btn.style.fontWeight = isSelected ? '700' : '500';
    }
  };

  for (const floor of floors) {
    const btn = document.createElement('button');
    btn.type = 'button';
    btn.className = 'anymap-indoor-floor-btn';
    btn.dataset.floor = String(floor);
    btn.textContent = typeof floor === 'number' ? `L${floor}` : String(floor);
    btn.style.cssText =
      'min-width:34px;padding:4px 8px;border:none;border-radius:6px;cursor:pointer;font-size:11px;';
    btn.addEventListener('click', () => {
      active = floor;
      updateStyles();
      options.onFloorChange(floor);
    });
    buttons.set(floor, btn);
    root.appendChild(btn);
  }

  updateStyles();

  return {
    element: root,
    setActiveFloor: (floor: string | number) => {
      if (buttons.has(floor)) {
        active = floor;
        updateStyles();
        options.onFloorChange(floor);
      }
    },
    getActiveFloor: () => active,
    destroy: () => root.remove(),
  };
}
