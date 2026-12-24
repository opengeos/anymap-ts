import { beforeEach, afterEach, describe, expect, it, vi } from 'vitest';
import { GeoEditor } from 'maplibre-gl-geo-editor';
import { Geoman } from '@geoman-io/maplibre-geoman-free';
import { GeoEditorPlugin } from '../../src/maplibre/plugins/GeoEditorPlugin';

interface MockEditorState {
  boundKeyHandler: ((e: KeyboardEvent) => void) | null;
  toolbar?: HTMLElement;
}

function setupMocks(): {
  mapContainer: HTMLElement;
  outsideElement: HTMLElement;
  map: any;
  editorState: MockEditorState;
  capturedKeyEvents: KeyboardEvent[];
} {
  const mapContainer = document.createElement('div');
  mapContainer.id = 'map-root';
  document.body.appendChild(mapContainer);

  const outsideElement = document.createElement('textarea');
  outsideElement.id = 'notebook-cell';
  document.body.appendChild(outsideElement);

  const editorState: MockEditorState = { boundKeyHandler: null };
  const capturedKeyEvents: KeyboardEvent[] = [];

  // Simulate the upstream geo-editor: register a document-level keydown
  // listener as part of `addControl` (which fires the editor's onAdd).
  const map: any = {
    addControl: vi.fn().mockImplementation(() => {
      const handler = (event: KeyboardEvent) => {
        capturedKeyEvents.push(event);
      };
      editorState.boundKeyHandler = handler;
      document.addEventListener('keydown', handler);
    }),
    removeControl: vi.fn().mockImplementation(() => {
      if (editorState.boundKeyHandler) {
        document.removeEventListener('keydown', editorState.boundKeyHandler);
        editorState.boundKeyHandler = null;
      }
    }),
    on: vi.fn(),
    getContainer: vi.fn().mockReturnValue(mapContainer),
  };

  vi.mocked(GeoEditor).mockImplementationOnce(function MockGeoEditor() {
    const instance: any = {
      setGeoman: vi.fn(),
      getFeatures: vi.fn().mockReturnValue({ type: 'FeatureCollection', features: [] }),
      loadGeoJson: vi.fn(),
      selectFeatures: vi.fn(),
      deleteSelectedFeatures: vi.fn(),
      getSelectedFeatures: vi.fn().mockReturnValue([]),
      enableDrawMode: vi.fn(),
      enableEditMode: vi.fn(),
      disableAllModes: vi.fn(),
    };
    // The plugin reads `boundKeyHandler` directly off the editor after
    // addControl runs, so expose it as a live getter on the mock.
    Object.defineProperty(instance, 'boundKeyHandler', {
      configurable: true,
      get: () => editorState.boundKeyHandler,
      set: (value: ((e: KeyboardEvent) => void) | null) => {
        editorState.boundKeyHandler = value;
      },
    });
    Object.defineProperty(instance, 'toolbar', { get: () => editorState.toolbar });
    return instance;
  });

  vi.mocked(Geoman).mockImplementationOnce(function MockGeoman() {
    return {} as any;
  });

  return { mapContainer, outsideElement, map, editorState, capturedKeyEvents };
}

describe('GeoEditorPlugin keyboard scoping (issue #175)', () => {
  let activePlugin: GeoEditorPlugin | null = null;

  beforeEach(() => {
    vi.clearAllMocks();
    vi.useFakeTimers();
  });

  afterEach(() => {
    // Always destroy the plugin so the document-level keydown listener it
    // installs doesn't leak across tests (jsdom keeps `document` between
    // tests; clearing `document.body.innerHTML` does not remove listeners).
    activePlugin?.destroy();
    activePlugin = null;
    vi.useRealTimers();
    document.body.innerHTML = '';
  });

  it('does not forward keydown events fired outside the map container', () => {
    const { mapContainer, outsideElement, map, editorState, capturedKeyEvents } = setupMocks();

    const plugin = new GeoEditorPlugin(map);
    activePlugin = plugin;
    plugin.initialize({}, vi.fn());

    // Force the gm:loaded fallback timeout to create the GeoEditor.
    vi.advanceTimersByTime(1100);

    expect(map.addControl).toHaveBeenCalledTimes(1);
    // The plugin must have replaced the upstream listener: the upstream
    // boundKeyHandler is no longer registered on `document`.
    expect(editorState.boundKeyHandler).not.toBeNull();

    // Fire a Ctrl+C from a "notebook cell" outside the map — the upstream
    // handler must NOT see it.
    outsideElement.dispatchEvent(
      new KeyboardEvent('keydown', {
        key: 'c',
        ctrlKey: true,
        bubbles: true,
        cancelable: true,
      })
    );

    expect(capturedKeyEvents).toHaveLength(0);

    // Fire the same shortcut from inside the map container — the upstream
    // handler must still receive it so map shortcuts keep working.
    mapContainer.dispatchEvent(
      new KeyboardEvent('keydown', {
        key: 'c',
        ctrlKey: true,
        bubbles: true,
        cancelable: true,
      })
    );

    expect(capturedKeyEvents).toHaveLength(1);
    expect(capturedKeyEvents[0].key).toBe('c');
  });

  it('removes the wrapped keydown listener on destroy', () => {
    const { mapContainer, map, capturedKeyEvents } = setupMocks();

    const plugin = new GeoEditorPlugin(map);
    activePlugin = plugin;
    plugin.initialize({}, vi.fn());
    vi.advanceTimersByTime(1100);

    plugin.destroy();
    activePlugin = null;

    mapContainer.dispatchEvent(
      new KeyboardEvent('keydown', {
        key: 'c',
        ctrlKey: true,
        bubbles: true,
        cancelable: true,
      })
    );

    expect(capturedKeyEvents).toHaveLength(0);
  });

  it('queues loadFeatures() called before gm:loaded and flushes once ready (issue #196)', () => {
    const { map } = setupMocks();
    let gmLoadedCb: (() => void) | null = null;
    map.on = vi.fn((event: string, cb: () => void) => {
      if (event === 'gm:loaded') gmLoadedCb = cb;
    });
    map.off = vi.fn();

    const plugin = new GeoEditorPlugin(map);
    activePlugin = plugin;
    const onDataChange = vi.fn();
    plugin.initialize({}, onDataChange);

    expect(plugin.isReady()).toBe(false);
    const fc = {
      type: 'FeatureCollection' as const,
      features: [
        {
          type: 'Feature' as const,
          geometry: { type: 'Point' as const, coordinates: [1, 2] },
          properties: {},
        },
      ],
    };
    plugin.loadFeatures(fc);
    expect(plugin.isReady()).toBe(false);

    // Fire gm:loaded -> queued features should be loaded into GeoEditor
    gmLoadedCb!();
    expect(plugin.isReady()).toBe(true);
    const editor = plugin.getGeoEditor() as any;
    expect(editor.loadGeoJson).toHaveBeenCalledWith(fc);
    expect(onDataChange).toHaveBeenCalled();
  });
});

describe('GeoEditorPlugin options', () => {
  let plugin: GeoEditorPlugin | null = null;

  beforeEach(() => {
    vi.clearAllMocks();
    vi.useFakeTimers();
  });

  afterEach(() => {
    plugin?.destroy();
    plugin = null;
    vi.useRealTimers();
    document.body.innerHTML = '';
  });

  it('passes extra options to GeoEditor without replacing the sync callbacks', () => {
    const { map } = setupMocks();
    plugin = new GeoEditorPlugin(map);
    const extra = {
      enableToolShortcuts: false,
      showHelpButton: false,
      onFeatureCreate: 'not a function',
    } as any;
    plugin.initialize(extra, vi.fn());
    vi.advanceTimersByTime(1100);

    const options = vi.mocked(GeoEditor).mock.calls[0][0] as any;
    expect(options.enableToolShortcuts).toBe(false);
    expect(options.showHelpButton).toBe(false);
    expect(options.drawModes).toContain('polygon');
    expect(options.onFeatureCreate).toBeTypeOf('function');
  });

  /**
   * Add a toolbar whose height depends on its column count, since jsdom has no
   * layout: 1200px of buttons, inside a corner with 100px of other controls.
   * Another control's embedded toolbar comes first and must be left alone.
   */
  function addToolbar(mapContainer: HTMLElement, mapHeight: number): HTMLElement {
    mapContainer.innerHTML =
      '<div class="geo-editor-toolbar geo-editor-toolbar--vertical embedded"></div>' +
      '<div class="corner"><div class="geo-editor-control">' +
      '<div class="geo-editor-toolbar geo-editor-toolbar--vertical"></div></div></div>';
    const toolbar = mapContainer.querySelector<HTMLElement>('.corner .geo-editor-toolbar')!;
    const corner = mapContainer.querySelector<HTMLElement>('.corner')!;
    const height = () => {
      const columns = Number(/--columns-(\d)/.exec(toolbar.className)?.[1] ?? 1);
      return Math.min(1200 / columns, parseFloat(toolbar.style.maxHeight) || Infinity);
    };
    Object.defineProperty(mapContainer, 'clientHeight', { get: () => mapHeight });
    Object.defineProperty(toolbar, 'offsetHeight', { get: height });
    Object.defineProperty(corner, 'offsetHeight', { get: () => height() + 100 });
    return toolbar;
  }

  it.each([
    [1300, undefined, '2', ''],
    [700, undefined, '2', ''],
    [500, undefined, '3', ''],
    [300, undefined, '4', '200px'],
    [700, null, '2', ''],
    [700, 1, '', '600px'],
  ])('fits the toolbar to a %ipx map (columns: %s)', (mapHeight, columns, expected, maxHeight) => {
    const { map, mapContainer, editorState } = setupMocks();
    const toolbar = addToolbar(mapContainer, mapHeight);
    editorState.toolbar = toolbar;
    plugin = new GeoEditorPlugin(map);
    plugin.initialize({ columns } as any, vi.fn());
    vi.advanceTimersByTime(1100);

    expect(/--columns-(\d)/.exec(toolbar.className)?.[1] ?? '').toBe(expected);
    expect(toolbar.style.maxHeight).toBe(maxHeight);
    expect(mapContainer.querySelector('.embedded')!.className).not.toContain('--columns-');
  });
});

describe('GeoEditorPlugin added twice', () => {
  let plugin: GeoEditorPlugin | null = null;

  beforeEach(() => {
    vi.clearAllMocks();
    vi.useFakeTimers();
  });

  afterEach(() => {
    plugin?.destroy();
    plugin = null;
    vi.mocked(Geoman).mockReset();
    vi.useRealTimers();
    document.body.innerHTML = '';
  });

  it.each([true, false])('reuses Geoman and replaces the toolbar (Geoman loaded: %s)', (loaded) => {
    const { map } = setupMocks();
    const geoman = { loaded: false };
    vi.mocked(Geoman).mockReset();
    vi.mocked(Geoman).mockImplementation(function MockGeoman() {
      return geoman as any;
    });
    plugin = new GeoEditorPlugin(map);
    plugin.initialize({}, vi.fn());
    vi.advanceTimersByTime(1100);
    const first = plugin.getGeoEditor() as any;
    geoman.loaded = loaded;

    setupMocks(); // Queue a mock for the second GeoEditor
    plugin.initialize({ position: 'top-left', snappingEnabled: false }, vi.fn());
    if (!loaded) vi.advanceTimersByTime(1100);

    const second = plugin.getGeoEditor() as any;
    expect(Geoman).toHaveBeenCalledTimes(1);
    expect(map.removeControl).toHaveBeenCalledExactlyOnceWith(first);
    expect(second).not.toBe(first);
    expect(second.setGeoman).toHaveBeenCalledWith(geoman);
    expect(map.addControl).toHaveBeenLastCalledWith(second, 'top-left');
    expect(first.snappingEnabled).toBe(false);
  });
});
