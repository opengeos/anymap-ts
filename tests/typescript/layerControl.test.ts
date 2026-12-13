import { describe, it, expect, vi, afterEach } from 'vitest';
import { AnymapLayerControl, type LayerControlEntry } from '../../src/core/LayerControl';

describe('AnymapLayerControl', () => {
  afterEach(() => {
    document.body.innerHTML = '';
  });

  function mountControl(
    overrides: Partial<ConstructorParameters<typeof AnymapLayerControl>[0]> = {},
    initialLayers: LayerControlEntry[] = [],
  ) {
    const onToggle = vi.fn();
    const onSelectBasemap = vi.fn();
    const onOpacityChange = vi.fn();
    const onRemove = vi.fn();
    const onZoomTo = vi.fn();
    const onReorder = vi.fn();

    const control = new AnymapLayerControl({
      title: 'Layers',
      position: 'top-right',
      collapsed: false,
      theme: 'light',
      onToggle,
      onSelectBasemap,
      onOpacityChange,
      onRemove,
      onZoomTo,
      onReorder,
      ...overrides,
    });
    document.body.appendChild(control.getElement());
    if (initialLayers.length > 0) {
      control.update(initialLayers);
    }
    return {
      control,
      el: control.getElement(),
      onToggle,
      onSelectBasemap,
      onOpacityChange,
      onRemove,
      onZoomTo,
      onReorder,
    };
  }

  it('toggles collapse/expand via toggle button, close button, and Escape key with count badge', () => {
    const { control, el } = mountControl({ collapsed: true }, [
      { id: 'roads', visible: true, opacity: 1 },
      { id: 'buildings', visible: false, opacity: 0.5 },
    ]);

    const toggleBtn = el.querySelector<HTMLButtonElement>('.anymap-lc-toggle')!;
    const badge = el.querySelector<HTMLSpanElement>('.anymap-lc-toggle-badge')!;
    const panel = el.querySelector<HTMLDivElement>('.anymap-lc-panel')!;

    expect(control.isCollapsed()).toBe(true);
    expect(panel.classList.contains('anymap-lc-collapsed')).toBe(true);
    expect(badge.hidden).toBe(false);
    expect(badge.textContent).toBe('2');

    // Expand via toggle button
    toggleBtn.click();
    expect(control.isCollapsed()).toBe(false);
    expect(panel.classList.contains('anymap-lc-collapsed')).toBe(false);
    expect(badge.hidden).toBe(true);
    expect(el.querySelector('.anymap-lc-count')?.textContent).toBe('1/2');

    // Collapse via Escape key
    panel.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }));
    expect(control.isCollapsed()).toBe(true);
    expect(badge.hidden).toBe(false);

    // Re-expand and collapse via close button
    toggleBtn.click();
    expect(control.isCollapsed()).toBe(false);
    el.querySelector<HTMLButtonElement>('.anymap-lc-close')!.click();
    expect(control.isCollapsed()).toBe(true);

    control.destroy();
  });

  it('toggles layer visibility, opacity slider, and double-click exact opacity input', () => {
    const { control, el, onToggle, onOpacityChange } = mountControl({}, [
      { id: 'cities', label: 'US Cities', visible: true, opacity: 0.8, symbol: 'point', badge: 'GeoJSON' },
    ]);

    const card = el.querySelector<HTMLElement>('[data-layer-id="cities"]')!;
    expect(card).not.toBeNull();
    expect(card.querySelector('.anymap-lc-badge')?.textContent).toBe('GeoJSON');

    // Toggle visibility off
    const cb = card.querySelector<HTMLInputElement>('.anymap-lc-check')!;
    cb.checked = false;
    cb.dispatchEvent(new Event('change'));
    expect(onToggle).toHaveBeenCalledWith('cities', false);
    expect(card.classList.contains('is-hidden')).toBe(true);

    // Drag opacity slider
    const slider = card.querySelector<HTMLInputElement>('.anymap-lc-slider')!;
    const valLabel = card.querySelector<HTMLElement>('.anymap-lc-opacity-val')!;
    expect(valLabel.textContent).toBe('80%');
    slider.value = '45';
    slider.dispatchEvent(new Event('input'));
    expect(onOpacityChange).toHaveBeenCalledWith('cities', 0.45);
    expect(valLabel.textContent).toBe('45%');

    // Double-click opacity readout to enter exact value
    valLabel.dispatchEvent(new MouseEvent('dblclick', { bubbles: true }));
    const numInput = card.querySelector<HTMLInputElement>('.anymap-lc-opacity-edit')!;
    expect(numInput).not.toBeNull();
    numInput.value = '25';
    numInput.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true }));
    expect(onOpacityChange).toHaveBeenCalledWith('cities', 0.25);
    expect(card.querySelector('.anymap-lc-opacity-val')?.textContent).toBe('25%');

    // Blank exact-opacity input must not reset opacity to 0%
    onOpacityChange.mockClear();
    card.querySelector<HTMLElement>('.anymap-lc-opacity-val')!.dispatchEvent(
      new MouseEvent('dblclick', { bubbles: true }),
    );
    const blankInput = card.querySelector<HTMLInputElement>('.anymap-lc-opacity-edit')!;
    blankInput.value = '   ';
    blankInput.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true }));
    expect(onOpacityChange).not.toHaveBeenCalled();
    expect(card.querySelector('.anymap-lc-opacity-val')?.textContent).toBe('25%');

    control.destroy();
  });

  it('supports Show All / Hide All bulk actions and exclusive basemap radio switching', () => {
    const { control, el, onToggle, onSelectBasemap } = mountControl({}, [
      { id: 'layer-a', visible: true, opacity: 1 },
      { id: 'layer-b', visible: false, opacity: 1 },
      { id: 'basemap-osm', label: 'OSM', visible: true, group: 'basemap', exclusive: true, opacity: 1 },
      { id: 'basemap-sat', label: 'Satellite', visible: false, group: 'basemap', exclusive: true, opacity: 1 },
    ]);

    const actions = el.querySelector<HTMLDivElement>('.anymap-lc-actions')!;
    expect(actions.hidden).toBe(false);

    const [showAllBtn, hideAllBtn] = Array.from(
      actions.querySelectorAll<HTMLButtonElement>('button'),
    );

    // Show all makes layer-b visible
    showAllBtn.click();
    expect(onToggle).toHaveBeenCalledWith('layer-b', true);
    expect(el.querySelector('.anymap-lc-count')?.textContent).toBe('3/4');

    // Hide all hides layer-a and layer-b (leaves basemap alone)
    onToggle.mockClear();
    hideAllBtn.click();
    expect(onToggle).toHaveBeenCalledWith('layer-a', false);
    expect(onToggle).toHaveBeenCalledWith('layer-b', false);

    // Switch exclusive basemap radio
    const satRadio = el.querySelector<HTMLInputElement>(
      '[data-layer-id="basemap-sat"] input[type="radio"]',
    )!;
    expect(satRadio).not.toBeNull();
    satRadio.checked = true;
    satRadio.dispatchEvent(new Event('change'));
    expect(onSelectBasemap).toHaveBeenCalledWith('basemap-sat');

    control.destroy();
  });

  it('supports zoom-to-layer and inline-confirmed layer removal', () => {
    const { control, el, onZoomTo, onRemove } = mountControl({}, [
      { id: 'parcels', visible: true, opacity: 1 },
    ]);

    el.querySelector<HTMLButtonElement>('.anymap-lc-zoom-btn')!.click();
    expect(onZoomTo).toHaveBeenCalledWith('parcels');

    // Click trash -> shows inline confirmation; Cancel aborts
    el.querySelector<HTMLButtonElement>('.anymap-lc-remove-btn')!.click();
    expect(el.querySelector('.anymap-lc-confirm')).not.toBeNull();
    el.querySelector<HTMLButtonElement>('.anymap-lc-confirm-cancel')!.click();
    expect(el.querySelector('.anymap-lc-confirm')).toBeNull();
    expect(onRemove).not.toHaveBeenCalled();

    // Click trash -> Confirm removes layer
    el.querySelector<HTMLButtonElement>('.anymap-lc-remove-btn')!.click();
    el.querySelector<HTMLButtonElement>('.anymap-lc-confirm-ok')!.click();
    expect(onRemove).toHaveBeenCalledWith('parcels');
    expect(el.querySelector('[data-layer-id="parcels"]')).toBeNull();

    control.destroy();
  });

  it('shows search filter automatically when 6+ layers exist and filters live', () => {
    const manyLayers: LayerControlEntry[] = [
      { id: 'roads', visible: true },
      { id: 'rivers', visible: true },
      { id: 'parks', visible: true },
      { id: 'schools', visible: true },
      { id: 'railways', visible: true },
      { id: 'airports', visible: true },
    ];
    const { control, el } = mountControl({}, manyLayers);

    const searchWrap = el.querySelector<HTMLDivElement>('.anymap-lc-search-wrap')!;
    const searchInput = el.querySelector<HTMLInputElement>('.anymap-lc-search')!;
    expect(searchWrap.hidden).toBe(false);
    expect(el.querySelectorAll('.anymap-lc-item')).toHaveLength(6);

    searchInput.value = 'air';
    searchInput.dispatchEvent(new Event('input'));
    expect(el.querySelectorAll('.anymap-lc-item')).toHaveLength(1);
    expect(el.querySelector('[data-layer-id="airports"]')).not.toBeNull();

    el.querySelector<HTMLButtonElement>('.anymap-lc-search-clear')!.click();
    expect(el.querySelectorAll('.anymap-lc-item')).toHaveLength(6);

    control.destroy();
  });

  it('escapes untrusted layer names/badges and supports dark theme + corner classes', () => {
    const { control, el } = mountControl(
      { theme: 'dark', position: 'bottom-left', positioned: true },
      [
        {
          id: 'xss',
          label: '<img src=x onerror="window.__xss=1">Roads',
          badge: '<script>alert(1)</script>',
          color: '#ff0000;background:url(javascript:alert(1))',
          visible: true,
        },
      ],
    );

    expect(el.dataset.theme).toBe('dark');
    expect(el.classList.contains('anymap-lc-pos-bottom-left')).toBe(true);
    expect(el.querySelector('img')).toBeNull();
    expect(el.querySelector('script')).toBeNull();
    expect(el.textContent).toContain('<img src=x onerror="window.__xss=1">Roads');

    control.setTheme('light');
    expect(el.dataset.theme).toBe('light');

    control.destroy();
    expect(document.body.contains(el)).toBe(false);
  });
});
