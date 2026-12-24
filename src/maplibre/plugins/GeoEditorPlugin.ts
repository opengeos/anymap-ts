/**
 * MapLibre GL Geo Editor plugin integration.
 */

import type { Map as MapLibreMap } from 'maplibre-gl';
import { Geoman } from '@geoman-io/maplibre-geoman-free';
import { GeoEditor, type GeoEditorOptions as UpstreamGeoEditorOptions } from 'maplibre-gl-geo-editor';
import type { FeatureCollection, Feature } from 'geojson';
import type { ControlPosition } from '../../types/maplibre';

/**
 * Options for the geo editor. Anything not listed here is passed to
 * maplibre-gl-geo-editor unchanged.
 */
export interface GeoEditorOptions
  extends Omit<UpstreamGeoEditorOptions, 'position' | 'drawModes' | 'editModes' | 'fileModes'> {
  position?: ControlPosition;
  drawModes?: string[];
  editModes?: string[];
  fileModes?: string[];
}

/** Column count maplibre-gl-geo-editor uses when none is given. */
const DEFAULT_TOOLBAR_COLUMNS = 2;
/** Largest column count maplibre-gl-geo-editor has a toolbar layout for. */
const MAX_TOOLBAR_COLUMNS = 4;
const TOOLBAR_COLUMNS_CLASS = 'geo-editor-toolbar--columns-';

/**
 * Plugin for integrating maplibre-gl-geo-editor.
 */
export class GeoEditorPlugin {
  private map: MapLibreMap;
  private geoman: Geoman | null = null;
  private geoEditor: GeoEditor | null = null;
  private onDataChange: ((data: FeatureCollection) => void) | null = null;
  private wrappedKeyHandler: ((e: KeyboardEvent) => void) | null = null;
  private pendingFeatures: FeatureCollection | null = null;
  private fallbackTimer: ReturnType<typeof setTimeout> | null = null;
  private gmLoadedListener: (() => void) | null = null;
  private toolbarObserver: ResizeObserver | null = null;

  constructor(map: MapLibreMap) {
    this.map = map;
  }

  /**
   * Whether the underlying GeoEditor control has finished initializing.
   */
  isReady(): boolean {
    return this.geoEditor !== null;
  }

  /**
   * Initialize the geo editor control. Calling it again replaces the toolbar but
   * keeps the Geoman instance and its drawings: a map supports only one Geoman,
   * and tearing one down is asynchronous.
   */
  initialize(
    options: GeoEditorOptions,
    onDataChange: (data: FeatureCollection) => void
  ): void {
    this.releaseEditor(options.snappingEnabled ?? true);

    this.onDataChange = onDataChange;

    const {
      position = 'top-right',
      drawModes = ['polygon', 'line', 'rectangle', 'circle', 'marker'],
      editModes = ['select', 'drag', 'change', 'rotate', 'cut', 'delete', 'scale', 'copy', 'split', 'union', 'difference', 'simplify', 'lasso'],
      collapsed = false,
      fileModes = ['open', 'save'],
      showFeatureProperties = false,
      fitBoundsOnLoad = true,
      ...extraOptions
    } = options;

    // Helper to create GeoEditor once Geoman is ready
    const createGeoEditor = () => {
      if (this.geoEditor || !this.geoman) return; // Already created or destroyed

      if (this.fallbackTimer !== null) {
        clearTimeout(this.fallbackTimer);
        this.fallbackTimer = null;
      }
      if (this.gmLoadedListener) {
        (this.map as unknown as { off?(type: string, listener: () => void): void }).off?.(
          'gm:loaded',
          this.gmLoadedListener,
        );
        this.gmLoadedListener = null;
      }

      try {
        // Create GeoEditor with valid options
        this.geoEditor = new GeoEditor({
          ...extraOptions,
          position,
          drawModes: drawModes as any[],
          editModes: editModes as any[],
          fileModes: fileModes as any[],
          collapsed,
          showFeatureProperties,
          fitBoundsOnLoad,
          onFeatureCreate: () => this.syncFeatures(),
          onFeatureEdit: () => this.syncFeatures(),
          onFeatureDelete: () => this.syncFeatures(),
          onSelectionChange: () => this.syncFeatures(),
          onGeoJsonLoad: () => this.syncFeatures(),
        });

        // Connect Geoman to GeoEditor
        this.geoEditor.setGeoman(this.geoman!);

        // Add control to map
        this.map.addControl(this.geoEditor, position);

        // Scope the editor's document-level keyboard shortcuts to the map
        // container so they don't hijack Ctrl+C/V/Z/Y outside the widget
        // (e.g. in Marimo/Jupyter cell editors). See issue #175.
        this.scopeKeyboardShortcutsToMap();

        this.keepToolbarInsideMap(extraOptions.columns);

        // Flush any features queued via loadFeatures() before gm:loaded fired
        if (this.pendingFeatures) {
          const queued = this.pendingFeatures;
          this.pendingFeatures = null;
          this.geoEditor.loadGeoJson(queued);
          this.syncFeatures();
        }
      } catch (error) {
        console.error('Failed to create GeoEditor:', error);
      }
    };

    if (this.geoman?.loaded) {
      createGeoEditor();
      return;
    }

    // Initialize Geoman first
    this.geoman ??= new Geoman(this.map, {});

    // Listen for gm:loaded event
    // 'gm:loaded' is Geoman's own event, absent from MapLibre's typed event map.
    this.gmLoadedListener = createGeoEditor;
    (this.map as unknown as { on(type: string, listener: () => void): void }).on(
      'gm:loaded',
      createGeoEditor,
    );

    // Also set a timeout fallback in case gm:loaded doesn't fire
    this.fallbackTimer = setTimeout(() => {
      this.fallbackTimer = null;
      if (!this.geoEditor && this.geoman) {
        console.warn('gm:loaded event not received, initializing GeoEditor with timeout fallback');
        createGeoEditor();
      }
    }, 1000);
  }

  /**
   * Replace the geo-editor's document-level keydown handler with a wrapper
   * that only delegates to the original when the event originated inside the
   * map container. The upstream handler unconditionally calls
   * `preventDefault()` on Ctrl+C/V/Z/Y, which hijacks copy/paste/undo/redo in
   * Marimo or Jupyter cells when the widget is rendered. See issue #175.
   */
  private scopeKeyboardShortcutsToMap(): void {
    if (!this.geoEditor) return;

    // boundKeyHandler is a private field on GeoEditor; access defensively.
    const editor = this.geoEditor as unknown as {
      boundKeyHandler?: ((e: KeyboardEvent) => void) | null;
    };
    const originalHandler = editor.boundKeyHandler;
    if (typeof originalHandler !== 'function') return;

    document.removeEventListener('keydown', originalHandler);

    const mapContainer = this.map.getContainer();
    const wrappedHandler = (event: KeyboardEvent) => {
      const target = event.target;
      if (!(target instanceof Node) || !mapContainer.contains(target)) {
        return;
      }
      originalHandler(event);
    };
    document.addEventListener('keydown', wrappedHandler);
    // Point the editor's own reference at our wrapper so its `onRemove`
    // (called via `map.removeControl(geoEditor)`) cleans up the right
    // listener even when callers bypass `GeoEditorPlugin.destroy()`.
    editor.boundKeyHandler = wrappedHandler;
    this.wrappedKeyHandler = wrappedHandler;
  }

  /**
   * Keep every toolbar button reachable on short maps. The toolbar gets more
   * columns until it fits the map height, and scrolls if even the widest layout
   * is too tall. The layout follows map resizes, collapsing, and other controls being
   * added to the same corner.
   *
   * @param fixedColumns Column count set by the caller, which is left as is.
   */
  private keepToolbarInsideMap(fixedColumns?: number | null): void {
    const mapContainer = this.map.getContainer();
    // toolbar is a private field on GeoEditor; access defensively. Querying the
    // map for it could find the toolbar that the control grid embeds instead.
    const { toolbar } = this.geoEditor as unknown as { toolbar?: HTMLElement | null };
    const corner = toolbar?.closest('.geo-editor-control')?.parentElement;
    if (!toolbar?.classList.contains('geo-editor-toolbar--vertical') || !corner) return;
    if (typeof ResizeObserver === 'undefined') return;

    const fit = () => {
      const setColumns = (count: number) => {
        for (let n = 2; n <= MAX_TOOLBAR_COLUMNS; n++) {
          toolbar.classList.toggle(`${TOOLBAR_COLUMNS_CLASS}${n}`, n === count);
        }
      };
      const overflow = () => corner.offsetHeight - mapContainer.clientHeight;

      toolbar.style.maxHeight = '';
      toolbar.style.overflowY = '';
      toolbar.style.boxSizing = '';
      if (mapContainer.clientHeight === 0) return; // Hidden, e.g. an inactive tab

      if (fixedColumns == null) {
        let columns = DEFAULT_TOOLBAR_COLUMNS;
        setColumns(columns);
        while (overflow() > 0 && columns < MAX_TOOLBAR_COLUMNS) {
          setColumns(++columns);
        }
      }

      const excess = overflow();
      if (excess > 0) {
        toolbar.style.boxSizing = 'border-box';
        toolbar.style.maxHeight = `${Math.max(toolbar.offsetHeight - excess, 0)}px`;
        toolbar.style.overflowY = 'auto';
      }
    };

    fit();
    this.toolbarObserver = new ResizeObserver(fit);
    this.toolbarObserver.observe(mapContainer);
    this.toolbarObserver.observe(corner);
  }

  /**
   * Sync features to Python.
   */
  private syncFeatures(): void {
    if (this.geoEditor && this.onDataChange) {
      const features = this.geoEditor.getFeatures();
      this.onDataChange(features);
    }
  }

  /**
   * Get all features as GeoJSON.
   */
  getFeatures(): FeatureCollection {
    if (!this.geoEditor) {
      return { type: 'FeatureCollection', features: [] };
    }
    return this.geoEditor.getFeatures();
  }

  /**
   * Load GeoJSON features. Queues the features if GeoEditor is still initializing.
   */
  loadFeatures(geojson: FeatureCollection): void {
    if (!this.geoEditor) {
      this.pendingFeatures = geojson;
      return;
    }
    this.geoEditor.loadGeoJson(geojson);
    this.syncFeatures();
  }

  /**
   * Clear all features.
   */
  clear(): void {
    this.pendingFeatures = null;
    if (this.geoEditor) {
      // Get all features and delete them
      const features = this.geoEditor.getFeatures();
      for (const feature of features.features) {
        if (feature.id) {
          // Select and delete each feature
          this.geoEditor.selectFeatures([feature]);
          this.geoEditor.deleteSelectedFeatures();
        }
      }
      this.syncFeatures();
    }
  }

  /**
   * Get selected features.
   */
  getSelectedFeatures(): Feature[] {
    if (!this.geoEditor) {
      return [];
    }
    return this.geoEditor.getSelectedFeatures();
  }

  /**
   * Enable a draw mode.
   */
  enableDrawMode(mode: string): void {
    if (this.geoEditor) {
      this.geoEditor.enableDrawMode(mode as any);
    }
  }

  /**
   * Enable an edit mode.
   */
  enableEditMode(mode: string): void {
    if (this.geoEditor) {
      this.geoEditor.enableEditMode(mode as any);
    }
  }

  /**
   * Disable all modes.
   */
  disableAllModes(): void {
    if (this.geoEditor) {
      this.geoEditor.disableAllModes();
    }
  }

  /**
   * Get the GeoEditor instance.
   */
  getGeoEditor(): GeoEditor | null {
    return this.geoEditor;
  }

  /**
   * Remove the current editor so another can take over the same Geoman. After
   * its asynchronous teardown, an editor re-applies its own snapping state to
   * Geoman, which would override the state of its replacement.
   *
   * @param snappingEnabled Snapping state the replacement starts with.
   */
  private releaseEditor(snappingEnabled: boolean): void {
    // Both are private fields on GeoEditor. The public setSnapping() would
    // switch Geoman right away instead of after the teardown.
    const outgoing = this.geoEditor as unknown as {
      snappingEnabled: boolean;
      geoman: Geoman | null;
    } | null;
    const hasActiveModes = Object.keys(this.geoman?.actionInstances ?? {}).length > 0;
    if (outgoing) outgoing.snappingEnabled = snappingEnabled;
    this.removeEditor();
    // With nothing to tear down, both editors would enable snapping at once
    if (outgoing && !hasActiveModes) outgoing.geoman = null;
  }

  /**
   * Remove the geo editor toolbar and its listeners, leaving Geoman in place.
   */
  private removeEditor(): void {
    if (this.fallbackTimer !== null) {
      clearTimeout(this.fallbackTimer);
      this.fallbackTimer = null;
    }
    if (this.gmLoadedListener) {
      (this.map as unknown as { off?(type: string, listener: () => void): void }).off?.(
        'gm:loaded',
        this.gmLoadedListener,
      );
      this.gmLoadedListener = null;
    }
    this.toolbarObserver?.disconnect();
    this.toolbarObserver = null;
    if (this.wrappedKeyHandler) {
      document.removeEventListener('keydown', this.wrappedKeyHandler);
      this.wrappedKeyHandler = null;
    }
    if (this.geoEditor) {
      this.map.removeControl(this.geoEditor);
      this.geoEditor = null;
    }
  }

  /**
   * Destroy the geo editor.
   */
  destroy(): void {
    this.removeEditor();
    this.pendingFeatures = null;
    this.geoman = null;
    this.onDataChange = null;
  }
}
