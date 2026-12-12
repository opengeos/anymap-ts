/**
 * Interactive Solar / Sun Lighting Control for 3D maps (MapLibre & Cesium).
 */

export interface SunControlOptions {
  lat?: number;
  lng?: number;
  initialHour?: number;
  dayOfYear?: number;
  position?: 'top-left' | 'top-right' | 'bottom-left' | 'bottom-right';
  onSunChange: (sun: { hour: number; azimuth: number; altitude: number }) => void;
}

export interface SunControlHandle {
  element: HTMLElement;
  setHour: (hour: number) => void;
  destroy: () => void;
}

/**
 * Compute approximate solar azimuth and altitude (degrees) for a local solar hour.
 */
export function computeSolarAnglesForHour(
  lat: number,
  hour: number,
  dayOfYear = 172,
): { azimuth: number; altitude: number } {
  const decl = (23.44 * Math.PI) / 180 * Math.sin(((2 * Math.PI) / 365) * (dayOfYear - 81));
  const latRad = (lat * Math.PI) / 180;
  const ha = (((hour - 12) * 15) * Math.PI) / 180;

  const sinAlt = Math.sin(latRad) * Math.sin(decl) + Math.cos(latRad) * Math.cos(decl) * Math.cos(ha);
  const clampedSin = Math.max(-1, Math.min(1, sinAlt));
  const altRad = Math.asin(clampedSin);
  const altDeg = (altRad * 180) / Math.PI;

  const denom = Math.cos(altRad) * Math.cos(latRad);
  let azDeg = 180;
  if (Math.abs(denom) > 1e-6) {
    const cosAz = (Math.sin(decl) - Math.sin(altRad) * Math.sin(latRad)) / denom;
    const raw = (Math.acos(Math.max(-1, Math.min(1, cosAz))) * 180) / Math.PI;
    azDeg = ha > 0 ? 360 - raw : raw;
  }
  return {
    azimuth: Math.round(((azDeg % 360) + 360) % 360 * 10) / 10,
    altitude: Math.round(altDeg * 10) / 10,
  };
}

export function createSunControl(options: SunControlOptions): SunControlHandle {
  const lat = options.lat ?? 37.7749;
  const dayOfYear = options.dayOfYear ?? 172;
  let hour = options.initialHour ?? 14.0;

  const pos = options.position || 'top-left';
  const posCss =
    pos === 'top-right'
      ? 'top:12px;right:52px;'
      : pos === 'bottom-left'
        ? 'bottom:16px;left:12px;'
        : pos === 'bottom-right'
          ? 'bottom:16px;right:12px;'
          : 'top:12px;left:12px;';

  const root = document.createElement('div');
  root.className = 'anymap-sun-control';
  root.style.cssText = [
    'position:absolute',
    posCss,
    'z-index:998',
    'width:220px',
    'background:rgba(15,23,42,0.92)',
    'color:#f1f5f9',
    'border:1px solid rgba(148,163,184,0.35)',
    'border-radius:10px',
    'padding:8px 10px',
    'box-shadow:0 6px 18px rgba(0,0,0,0.3)',
    'font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif',
    'font-size:11px',
    'pointer-events:auto',
  ].join(';');

  const header = document.createElement('div');
  header.style.cssText = 'display:flex;justify-content:space-between;font-weight:600;margin-bottom:4px;';
  const title = document.createElement('span');
  title.textContent = 'Sun & Shadows';
  const timeLabel = document.createElement('span');
  timeLabel.className = 'anymap-sun-time';
  timeLabel.style.color = '#fbbf24';
  header.appendChild(title);
  header.appendChild(timeLabel);
  root.appendChild(header);

  const slider = document.createElement('input');
  slider.type = 'range';
  slider.min = '5';
  slider.max = '20';
  slider.step = '0.25';
  slider.value = String(hour);
  slider.style.cssText = 'width:100%;cursor:pointer;';
  root.appendChild(slider);

  const anglesEl = document.createElement('div');
  anglesEl.className = 'anymap-sun-angles';
  anglesEl.style.cssText = 'font-size:10px;color:#94a3b8;margin-top:3px;';
  root.appendChild(anglesEl);

  const applyHour = (nextHour: number): void => {
    hour = Math.max(0, Math.min(24, nextHour));
    slider.value = String(hour);
    const hh = Math.floor(hour);
    const mm = Math.round((hour - hh) * 60);
    timeLabel.textContent = `${String(hh).padStart(2, '0')}:${String(mm).padStart(2, '0')}`;
    const angles = computeSolarAnglesForHour(lat, hour, dayOfYear);
    anglesEl.textContent = `Azimuth ${angles.azimuth}° · Altitude ${angles.altitude}°`;
    options.onSunChange({ hour, ...angles });
  };

  slider.addEventListener('input', () => applyHour(Number(slider.value)));
  applyHour(hour);

  return {
    element: root,
    setHour: applyHour,
    destroy: () => root.remove(),
  };
}
