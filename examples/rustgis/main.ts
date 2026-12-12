import { RustGISRenderer } from '../../src/rustgis/RustGISRenderer';
import type { MapWidgetModel } from '../../src/types/anywidget';

const sampleProject = {
  format: 2,
  name: 'anymap-ts RustGIS Demo',
  maps: [
    {
      name: 'Map',
      layers: [],
      basemap: 'Atlas',
      camera: { center: { x: 0, y: 2000000 }, res: 25000, bearing: 0, pitch: 0 },
      bookmarks: [],
      graticule: true,
      projection: 'Globe',
      popup_mode: 'Topmost',
      label_display: { paused: false, locked: false, show_unplaced: false },
      editing: {
        relationships: [],
        snapping: { enabled: false, tolerance_px: 10, vertex: true, edge: true, end: true },
        topology: [],
        settings: { enabled: true, show_vertices: true, elevation: 'None', ground_to_grid: null },
      },
      swipe: null,
      view: {
        effects: {
          stars: true,
          sun_time: null,
          weather: 'None',
          vignette: false,
          edges: false,
          tilt_shift: false,
          grain: false,
          brightness: 0,
          contrast: 0,
          saturation: 0,
          sepia: 0,
        },
        wireframe: false,
        clip_distance: null,
        terrain: null,
      },
      animation: [],
      next_layer_id: 1,
      tiles: [],
    },
  ],
  active_map: 0,
  tables: [],
  next_table_id: 1,
  gp_history: [],
  layouts: [],
  folders: [],
  styles: [],
  ramps: [],
  tasks: [],
  gp_env: { extent: null, cell_size: null },
  models: [],
  workspaces: [],
  link_views: false,
  jobs: [],
  offline_areas: [],
  reports: [],
  presentations: [],
  notebooks: [],
  dl_models: [],
  shared: [],
  data_stores: [],
};

const state: Record<string, unknown> = {
  app_url: 'https://web.rustgis.app/',
  width: '100%',
  height: '100vh',
  lang: '',
  theme: '',
  _project: JSON.stringify(sampleProject),
  _js_calls: [],
  _js_events: [],
  _command_results: [],
};

const listeners = new Map<string, Set<() => void>>();
const model = {
  get: (key: string) => state[key],
  set: (key: string, val: unknown) => {
    state[key] = val;
    for (const cb of listeners.get(`change:${key}`) || []) cb();
  },
  save_changes: () => {},
  on: (event: string, cb: () => void) => {
    if (!listeners.has(event)) listeners.set(event, new Set());
    listeners.get(event)!.add(cb);
  },
  off: (event: string, cb?: () => void) => {
    if (!cb) listeners.delete(event);
    else listeners.get(event)?.delete(cb);
  },
} as unknown as MapWidgetModel;

const app = document.getElementById('app')!;
const renderer = new RustGISRenderer(model, app);
renderer.initialize();
