import { describe, it, expect, vi } from 'vitest';
import { createIndoorControl } from '../../src/core/indoorControl';
import { computeSolarAnglesForHour, createSunControl } from '../../src/core/sunControl';
import { createSelectionControl, pointInPolygon } from '../../src/core/selectionControl';

describe('3D Controls & Spatial Selection (Pillar 4)', () => {
  it('switches indoor floors and fires floor change callbacks', () => {
    const changes: Array<string | number> = [];
    const ctrl = createIndoorControl({
      floors: [3, 2, 1],
      activeFloor: 1,
      title: 'Level',
      onFloorChange: (f) => changes.push(f),
    });
    document.body.appendChild(ctrl.element);
    expect(ctrl.getActiveFloor()).toBe(1);

    const btns = ctrl.element.querySelectorAll('.anymap-indoor-floor-btn');
    expect(btns).toHaveLength(3);
    (btns[0] as HTMLButtonElement).click();
    expect(ctrl.getActiveFloor()).toBe(3);
    expect(changes).toEqual([3]);
    ctrl.destroy();
  });

  it('computes solar altitude/azimuth and updates on slider change', () => {
    const noon = computeSolarAnglesForHour(37.8, 12.0, 172);
    expect(noon.altitude).toBeGreaterThan(60);
    expect(noon.azimuth).toBeGreaterThan(150);
    expect(noon.azimuth).toBeLessThan(210);

    const updates: Array<{ hour: number; azimuth: number; altitude: number }> = [];
    const sun = createSunControl({
      lat: 37.8,
      initialHour: 10.0,
      onSunChange: (s) => updates.push(s),
    });
    document.body.appendChild(sun.element);
    expect(updates).toHaveLength(1);
    sun.setHour(16.5);
    expect(updates).toHaveLength(2);
    expect(sun.element.querySelector('.anymap-sun-time')?.textContent).toBe('16:30');
    sun.destroy();
  });

  it('tests pointInPolygon and toggles box/lasso selection modes cleanly', () => {
    const square: Array<[number, number]> = [
      [0, 0],
      [10, 0],
      [10, 10],
      [0, 10],
    ];
    expect(pointInPolygon(5, 5, square)).toBe(true);
    expect(pointInPolygon(15, 5, square)).toBe(false);

    const host = document.createElement('div');
    document.body.appendChild(host);
    const onClear = vi.fn();
    const sel = createSelectionControl({
      container: host,
      onSelect: vi.fn(),
      onClear,
    });
    host.appendChild(sel.element);

    expect(sel.getMode()).toBe('none');
    (sel.element.querySelector('.anymap-select-box') as HTMLButtonElement).click();
    expect(sel.getMode()).toBe('box');
    (sel.element.querySelector('.anymap-select-lasso') as HTMLButtonElement).click();
    expect(sel.getMode()).toBe('lasso');
    (sel.element.querySelector('.anymap-select-clear') as HTMLButtonElement).click();
    expect(sel.getMode()).toBe('none');
    expect(onClear).toHaveBeenCalledTimes(1);

    sel.destroy();
    host.remove();
  });
});
