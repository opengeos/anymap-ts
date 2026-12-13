import type { AnyModel } from '@anywidget/types';
import type { VisState, MapState } from '../types/keplergl';

// Keep React, styled-components, WebGL and Kepler's global styles local to each
// view. This same-origin frame shares the host's privileges. Pin and integrity-
// check every dependency and keep user data out of srcdoc.
const runtime = `<!doctype html><html><head>
<style>body{margin:0;overflow:hidden;font:14px sans-serif}
body.hide-table .show-data-table{display:none}</style>
<link rel="stylesheet" href="https://cdn.jsdelivr.net/npm/kepler.gl@3.2.6/umd/keplergl.min.css" crossorigin="anonymous" integrity="sha384-u8qEnz9ltEEh5MmHMTKZ2g+/pjPg1fI4Jgnmpu/UocZD3zCuGfldxCPCNdA6N9LS">
</head><body><div id="app" role="status">Loading Kepler.gl…</div>
<script src="https://cdn.jsdelivr.net/npm/react@18.3.1/umd/react.production.min.js" crossorigin="anonymous" integrity="sha384-DGyLxAyjq0f9SPpVevD6IgztCFlnMF6oW/XQGmfe+IsZ8TqEiDrcHkMLKI6fiB/Z"></script>
<script src="https://cdn.jsdelivr.net/npm/react-dom@18.3.1/umd/react-dom.production.min.js" crossorigin="anonymous" integrity="sha384-gTGxhz21lVGYNMcdJOyq01Edg0jhn/c22nsx0kyqP0TxaV5WVdsSH1fSDUf5YJj1"></script>
<script src="https://cdn.jsdelivr.net/npm/redux@4.2.1/dist/redux.min.js" crossorigin="anonymous" integrity="sha384-rG4GKxh/ojcHqPD0zvAWGoTbdtGOR9jTH1oeTQ5pnRNDgts3oclAi9EI63TxXfMb"></script>
<script src="https://cdn.jsdelivr.net/npm/react-redux@8.1.3/dist/react-redux.min.js" crossorigin="anonymous" integrity="sha384-SolceUhVnIawRDbgCOJYlDOxNY288CfgrFwenvmpC4S9ucmE/Sd+rBLIKeoI/3u1"></script>
<script src="https://cdn.jsdelivr.net/npm/react-is@18.3.1/umd/react-is.production.min.js" crossorigin="anonymous" integrity="sha384-XYVQ7LtYqgha4ByzNRLR6NHo9p0yVDvmTNuQkiIweU0U8WqLWBkH1L771VlP6fYx"></script>
<script src="https://cdn.jsdelivr.net/npm/styled-components@6.1.8/dist/styled-components.min.js" crossorigin="anonymous" integrity="sha384-kVzFUnoDFb5otuQ40F8HfY1/VWy+z4vDBuws9bxMLWv60gu1KlsJb49KJqwnqJvI"></script>
<script src="https://cdn.jsdelivr.net/npm/kepler.gl@3.2.6/umd/keplergl.min.js" crossorigin="anonymous" integrity="sha384-suBnOQlWyunpE4xAsqdwCES/aBXIO+ufS/S7pOauvSrbpHGqntRQkKFMRXQlfP1B"></script>
</body></html>`;

function isAllowedAssetBaseUrl(raw: string): boolean {
  try {
    const parsed = new URL(raw);
    if (parsed.protocol === 'https:') return true;
    if (
      parsed.protocol === 'http:' &&
      (parsed.hostname === 'localhost' || parsed.hostname === '127.0.0.1')
    ) {
      return true;
    }
    return false;
  } catch {
    return false;
  }
}

function buildRuntime(assetBaseUrl?: string, allowCustomBase?: boolean): string {
  const base = (assetBaseUrl || '').trim().replace(/\/+$/, '');
  if (!base || !allowCustomBase || !isAllowedAssetBaseUrl(base)) {
    return runtime;
  }
  const safeBase = base
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;');
  return `<!doctype html><html><head>
<style>body{margin:0;overflow:hidden;font:14px sans-serif}
body.hide-table .show-data-table{display:none}</style>
<link rel="stylesheet" href="${safeBase}/keplergl.min.css" crossorigin="anonymous" integrity="sha384-u8qEnz9ltEEh5MmHMTKZ2g+/pjPg1fI4Jgnmpu/UocZD3zCuGfldxCPCNdA6N9LS">
</head><body><div id="app" role="status">Loading Kepler.gl…</div>
<script src="${safeBase}/react.production.min.js" crossorigin="anonymous" integrity="sha384-DGyLxAyjq0f9SPpVevD6IgztCFlnMF6oW/XQGmfe+IsZ8TqEiDrcHkMLKI6fiB/Z"></script>
<script src="${safeBase}/react-dom.production.min.js" crossorigin="anonymous" integrity="sha384-gTGxhz21lVGYNMcdJOyq01Edg0jhn/c22nsx0kyqP0TxaV5WVdsSH1fSDUf5YJj1"></script>
<script src="${safeBase}/redux.min.js" crossorigin="anonymous" integrity="sha384-rG4GKxh/ojcHqPD0zvAWGoTbdtGOR9jTH1oeTQ5pnRNDgts3oclAi9EI63TxXfMb"></script>
<script src="${safeBase}/react-redux.min.js" crossorigin="anonymous" integrity="sha384-SolceUhVnIawRDbgCOJYlDOxNY288CfgrFwenvmpC4S9ucmE/Sd+rBLIKeoI/3u1"></script>
<script src="${safeBase}/react-is.production.min.js" crossorigin="anonymous" integrity="sha384-XYVQ7LtYqgha4ByzNRLR6NHo9p0yVDvmTNuQkiIweU0U8WqLWBkH1L771VlP6fYx"></script>
<script src="${safeBase}/styled-components.min.js" crossorigin="anonymous" integrity="sha384-kVzFUnoDFb5otuQ40F8HfY1/VWy+z4vDBuws9bxMLWv60gu1KlsJb49KJqwnqJvI"></script>
<script src="${safeBase}/keplergl.min.js" crossorigin="anonymous" integrity="sha384-suBnOQlWyunpE4xAsqdwCES/aBXIO+ufS/S7pOauvSrbpHGqntRQkKFMRXQlfP1B"></script>
</body></html>`;
}

interface Config {
  mapState?: MapState;
  visState?: VisState;
}

interface Dataset {
  info?: { id: string; label: string };
  data: any;
}

interface Call {
  id: number;
  method: string;
  args: unknown[];
  kwargs: Record<string, any>;
}

// The UMD build exposes React and Redux as globals in the child window.
type Runtime = Window & {
  React: any;
  ReactDOM: any;
  ReactRedux: any;
  Redux: any;
  KeplerGl: any;
};

function processData(k: Runtime['KeplerGl'], data: Dataset['data']) {
  if (Array.isArray(data)) {
    // Kepler infers column names only from the first row.
    const columns = new Set<string>();
    let shortest = Infinity;
    for (const row of data) {
      const names = Object.keys(row);
      shortest = Math.min(shortest, names.length);
      for (const name of names) columns.add(name);
    }
    if (!columns.size) return { fields: [], rows: [] };
    if (shortest === columns.size) return k.processRowObject(data);
    const defaults = Object.fromEntries(Array.from(columns, (name) => [name, null]));
    return k.processRowObject(data.map((row) => ({ ...defaults, ...row })));
  }
  if (data.type !== 'geojson') return data;
  const geo = data.data;
  if (geo.type === 'FeatureCollection') return k.processGeojson(geo);
  const feature = geo.type === 'Feature' ? geo : { type: 'Feature', properties: {}, geometry: geo };
  return k.processGeojson({ type: 'FeatureCollection', features: [feature] });
}

// Configurations are JSON documents. Ignore only the three camera traits,
// leaving pitch, bearing and other saved map options on the full load path.
function nonCameraConfig(config: Config) {
  const {
    longitude: _longitude,
    latitude: _latitude,
    zoom: _zoom,
    ...rest
  } = config.mapState ?? {};
  return JSON.stringify({ ...config, mapState: rest });
}

function render({ model, el }: { model: AnyModel; el: HTMLElement }) {
  const frame = document.createElement('iframe');
  const description = document.createElement('span');
  description.hidden = true;
  description.id = 'kepler-' + crypto.getRandomValues(new Uint32Array(2)).join('-');
  frame.setAttribute('aria-describedby', description.id);
  frame.title = 'Kepler.gl';
  frame.style.cssText = 'display:block;border:0;';
  frame.allowFullscreen = true;
  const resize = () => {
    frame.style.width = model.get('width') || '100%';
    frame.style.height = model.get('height') || '600px';
  };
  resize();

  let datasets: Record<string, Dataset> = model.get('datasets') || {};
  const getConfig = (): Config => model.get('config')?.config ?? model.get('config') ?? {};
  let config = getConfig();
  let center = model.get('center') || [-122.4, 37.8];
  let zoom = model.get('zoom') ?? 10;
  let cameraPending = false;
  let configPending = true;
  let dirty = true;
  let update: (() => void) | undefined;
  let dispose: ((flush?: boolean) => void) | undefined;
  let pending = 0;
  let syncing = false;

  function describeView() {
    const vis = config.visState;
    const layers = (vis?.layers ?? []).map((layer) => layer.config?.label || layer.type);
    const filters = (vis?.filters ?? []).flatMap((filter) => filter.name ?? []);
    description.textContent = [
      `Datasets: ${Object.keys(datasets).join(', ') || 'none'}.`,
      `Layers: ${layers.join(', ') || 'none'}.`,
      `Filters: ${filters.join(', ') || 'none'}.`,
      `Longitude ${center[0].toFixed(4)}, latitude ${center[1].toFixed(4)}, zoom ${zoom}.`,
    ].join(' ');
  }

  // Coalesce related trait updates before dispatching to Kepler.
  function schedule() {
    describeView();
    if (update && !pending)
      pending = requestAnimationFrame(() => {
        pending = 0;
        update?.();
      });
  }

  // Only live models lack the standalone command log. Hold live calls until
  // the kernel replies so an older setConfig cannot overwrite newer edits.
  const initialCalls: Call[] | undefined = model.get('_js_calls');
  let buffered: Call[] | undefined =
    initialCalls == null && typeof model.send === 'function' ? [] : undefined;
  const applied = new Set<number>();
  let lastId = 0;
  function supersedeBuffered(method: string) {
    // The same call can also arrive in the replay response.
    for (const call of buffered ?? []) {
      if (call.method === method) applied.add(call.id);
    }
  }
  function applyCalls(calls: Call[]) {
    for (const { id, method, args = [], kwargs = {} } of calls) {
      if (applied.has(id)) continue;
      applied.add(id);
      lastId = Math.max(lastId, id);
      const vis = config.visState ?? {};
      switch (method) {
        case 'addData':
          if (!kwargs.dataId || kwargs.data == null) continue;
          datasets = { ...datasets, [kwargs.dataId]: { data: kwargs.data } };
          break;
        case 'removeData':
          if (!kwargs.dataId) continue;
          datasets = { ...datasets };
          delete datasets[kwargs.dataId];
          break;
        case 'setConfig':
          if (!kwargs.config) continue;
          config = kwargs.config.config ?? kwargs.config;
          center = [
            config.mapState?.longitude ?? center[0],
            config.mapState?.latitude ?? center[1],
          ];
          zoom = config.mapState?.zoom ?? zoom;
          cameraPending = false;
          configPending = true;
          break;
        case 'addLayer':
        case 'addFilter': {
          const key = method === 'addLayer' ? 'layers' : 'filters';
          const item = kwargs.layer ?? kwargs.filter;
          if (!item) continue;
          const list = vis[key] ?? [];
          if (list.some((v) => JSON.stringify(v) === JSON.stringify(item))) continue;
          configPending = true;
          config = { ...config, visState: { ...vis, [key]: [...list, item] } };
          break;
        }
        case 'flyTo': {
          const lng = kwargs.lng ?? args[0];
          const lat = kwargs.lat ?? args[1];
          if (Number.isFinite(lng) && Number.isFinite(lat)) center = [lng, lat];
          if (Number.isFinite(kwargs.zoom)) zoom = kwargs.zoom;
          cameraPending = true;
          continue;
        }
        case 'fitBounds': {
          const raw = kwargs.bounds ?? args[0];
          let west: number;
          let south: number;
          let east: number;
          let north: number;
          if (Array.isArray(raw) && raw.length >= 4) {
            [west, south, east, north] = raw.slice(0, 4).map(Number);
          } else if (
            Array.isArray(raw) &&
            raw.length === 2 &&
            Array.isArray(raw[0]) &&
            Array.isArray(raw[1])
          ) {
            [west, south] = (raw[0] as unknown[]).map(Number);
            [east, north] = (raw[1] as unknown[]).map(Number);
          } else {
            continue;
          }
          if (![west, south, east, north].every((v) => Number.isFinite(v))) continue;
          const eastN = east < west ? east + 360 : east;
          let lng = (west + eastN) / 2;
          if (lng > 180 || lng < -180) {
            lng = ((((lng + 180) % 360) + 360) % 360) - 180;
          }
          const lat = (south + north) / 2;
          const span = Math.max(Math.abs(eastN - west), Math.abs(north - south), 0.001);
          center = [lng, lat];
          zoom = Math.max(0, Math.min(20, Math.log2(360 / span)));
          cameraPending = true;
          continue;
        }
        default:
          continue;
      }
      dirty = true;
    }
    schedule();
  }

  function mount() {
    // Moving a notebook output can recreate the iframe document. Retire
    // the old subscription and populate the fresh store from this view.
    dispose?.(true);
    dispose = undefined;
    update = undefined;
    dirty = true;
    configPending = true;
    const win = frame.contentWindow as Runtime;
    const { React, ReactDOM, ReactRedux, Redux, KeplerGl: k } = win;
    const app = win.document.getElementById('app');
    if (!app) return; // An initial about:blank load can precede srcdoc.
    if (!k || !React || !ReactDOM || !Redux || !ReactRedux) {
      app.textContent = 'Could not load Kepler.gl. Check your connection to cdn.jsdelivr.net.';
      return;
    }
    app.removeAttribute('role');
    const store = Redux.createStore(
      Redux.combineReducers({
        keplerGl: k.keplerGlReducer.initialState({ uiState: { currentModal: null } }),
      }),
      Redux.applyMiddleware(...k.enhanceReduxMiddleware([])),
    );
    const root = ReactDOM.createRoot(app);
    const draw = () => {
      win.document.body.classList.toggle('hide-table', model.get('show_data_table') === false);
      root.render(
        React.createElement(
          ReactRedux.Provider,
          { store },
          React.createElement(k.KeplerGl, {
            id: 'map',
            width: win.innerWidth,
            height: win.innerHeight,
            readOnly: model.get('read_only'),
            mapboxApiAccessToken: model.get('mapbox_token') || '',
          }),
        ),
      );
    };
    ReactDOM.flushSync(draw);
    win.addEventListener('resize', draw);
    // Kepler's reducer also changes during initialization and pointer hover.
    // Publish only edits after user input and debounce continuous pan/zoom.
    let edited = false;
    let timer = 0;
    let previous = '';
    let previousSelection = '';
    function snapshot() {
      return k.KeplerGlSchema.getConfigToSave(store.getState().keplerGl.map);
    }
    function startEditing() {
      if (!edited) previous = JSON.stringify(snapshot());
      edited = true;
    }
    const inputs = ['pointerdown', 'keydown', 'wheel'];
    for (const event of inputs) win.addEventListener(event, startEditing, true);
    function publish() {
      if (!edited || configPending || !model.save_changes) return;
      const saved = snapshot();
      const serialized = JSON.stringify(saved);
      const vis = store.getState()?.keplerGl?.map?.visState;
      const clickedObj = vis?.clicked?.object ?? null;
      const selectionSerialized = JSON.stringify(clickedObj);
      const configChanged = previous !== serialized;
      const selectionChanged = previousSelection !== selectionSerialized;
      if (!configChanged && !selectionChanged) return;
      syncing = true;
      try {
        if (configChanged) {
          previous = serialized;
          const local = JSON.parse(serialized);
          config = local.config;
          if (cameraPending) {
            // The editor snapshot predates the Python move. Preserve the new
            // camera in config as well as in the standalone traits.
            Object.assign(local.config.mapState, { longitude: center[0], latitude: center[1], zoom });
          } else {
            const { longitude, latitude, zoom: level } = saved.config.mapState;
            center = [longitude, latitude];
            zoom = level;
            model.set('center', center);
            model.set('zoom', zoom);
          }
          model.set('config', model.get('config')?.config ? local : config);
        }
        if (vis) {
          if (configChanged && Array.isArray(vis.filters)) {
            model.set('active_filters', vis.filters);
          }
          if (selectionChanged) {
            previousSelection = selectionSerialized;
            model.set('selected_features', clickedObj ? [clickedObj] : []);
          }
        }
        model.save_changes();
        if (configChanged) {
          describeView();
        }
      } finally {
        syncing = false;
      }
    }
    let loaded = store.getState().keplerGl.map.visState.datasets;
    const unsubscribe = store.subscribe(() => {
      const before = loaded;
      loaded = store.getState().keplerGl.map.visState.datasets;
      if (!edited || !model.save_changes) return;
      // Only propagate actual deletions. A dataset still being processed
      // might not yet have an entry in Redux.
      if (before !== loaded) {
        const removed = Object.keys(before).filter(
          (id) => !Object.hasOwn(loaded, id) && Object.hasOwn(datasets, id),
        );
        if (removed.length) {
          datasets = { ...datasets };
          for (const id of removed) delete datasets[id];
          syncing = true;
          try {
            model.set('datasets', datasets);
            model.save_changes();
            describeView();
          } finally {
            syncing = false;
          }
        }
      }
      clearTimeout(timer);
      timer = window.setTimeout(publish, 200);
    });
    // Trait updates replace datasets. Reuse processed rows while only
    // the layer or filter config changes, without retaining removed data.
    const processed = new WeakMap<Dataset, ReturnType<typeof processData>>();
    let managed = new Map<string, Dataset>();
    update = () => {
      draw();
      if (!dirty && !cameraPending) return;
      // Flush unsaved editor changes before replacing data. An explicit
      // config from Python takes precedence over a pending editor snapshot.
      clearTimeout(timer);
      publish();
      edited = false;
      const camera = { longitude: center[0], latitude: center[1], zoom };
      const mapState = cameraPending
        ? { ...config.mapState, ...camera }
        : { ...camera, ...config.mapState };
      // Preserve the effective view across later data updates and reloads.
      config = { ...config, mapState };
      cameraPending = false;
      if (!dirty) {
        store.dispatch(k.updateMap(camera));
        return;
      }
      // Trait serialization recreates objects even for unchanged datasets.
      // Reuse equal entries, but remove changed row tables before adding
      // their replacements. Kepler cannot update row containers in place.
      const next = new Map(Object.entries(datasets));
      for (const [id, previous] of managed) {
        const entry = next.get(id);
        // Serialized trait data can have arbitrary keys such as valueOf.
        // Never invoke methods on user-provided records.
        if (previous === entry || (entry && JSON.stringify(previous) === JSON.stringify(entry))) {
          next.set(id, previous);
        } else if (Object.hasOwn(loaded, id)) {
          store.dispatch(k.removeDataset(id));
        }
      }
      managed = next;
      const data = Array.from(managed, ([id, dataset]) => {
        if (!processed.has(dataset)) processed.set(dataset, processData(k, dataset.data));
        return { info: dataset.info ?? { id, label: id }, data: processed.get(dataset) };
      });
      store.dispatch(
        k.addDataToMap({
          datasets: data,
          options: { centerMap: false },
          config: { version: 'v1', config: { ...config, mapState } },
        }),
      );
      dirty = false;
      configPending = false;
    };
    dispose = (flush = false) => {
      clearTimeout(timer);
      if (flush) publish();
      unsubscribe();
      for (const event of inputs) win.removeEventListener(event, startEditing, true);
      win.removeEventListener('resize', draw);
      root.unmount();
    };
    update();
  }

  const listeners: Record<string, (...args: any[]) => void> = {
    'change:width': resize,
    'change:height': resize,
    'change:read_only': schedule,
    'change:show_data_table': schedule,
    'change:mapbox_token': schedule,
    'change:datasets': () => {
      if (syncing) return;
      datasets = model.get('datasets');
      dirty = true;
      schedule();
    },
    'change:config': () => {
      if (syncing) return;
      supersedeBuffered('setConfig');
      supersedeBuffered('addLayer');
      supersedeBuffered('addFilter');
      const next = getConfig();
      const cameraOnly = nonCameraConfig(next) === nonCameraConfig(config);
      config = next;
      if (cameraOnly) {
        // Python mirrors camera changes in mapState for subsequent exports.
        // Keep the current editor and datasets mounted during these moves.
        const view = next.mapState ?? {};
        const lng = view.longitude ?? center[0];
        const lat = view.latitude ?? center[1];
        const level = view.zoom ?? zoom;
        // A model echo must not interrupt a gesture that has continued
        // since the last published snapshot.
        if (lng === center[0] && lat === center[1] && level === zoom) return;
        center = [lng, lat];
        zoom = level;
        cameraPending = true;
      } else {
        configPending = true;
        dirty = true;
      }
      schedule();
    },
    'change:center': () => {
      if (syncing) return;
      supersedeBuffered('flyTo');
      center = model.get('center');
      cameraPending = true;
      schedule();
    },
    'change:zoom': () => {
      if (syncing) return;
      supersedeBuffered('flyTo');
      zoom = model.get('zoom');
      cameraPending = true;
      schedule();
    },
    'change:_js_calls': () => applyCalls(model.get('_js_calls') ?? []),
    'msg:custom': (msg) => {
      if (msg?.type === 'js_call' && msg.call) {
        if (buffered) buffered.push(msg.call);
        else applyCalls([msg.call]);
      }
      if (msg?.type === 'js_calls_replay' && Array.isArray(msg.calls)) {
        const calls = [...msg.calls, ...(buffered ?? [])];
        buffered = undefined;
        applyCalls(calls.sort((a, b) => a.id - b.id));
      }
    },
  };
  for (const [name, fn] of Object.entries(listeners)) model.on(name, fn);
  // Exports supply _js_calls through the standalone model. In a live view
  // the log is Python-only, so request explicit call_js_method commands
  // queued before display. Trait-backed methods are excluded from replay.
  applyCalls(initialCalls ?? []);
  model.send?.({
    type: 'request_replay',
    after_id: lastId,
    ...(buffered && { reply_if_empty: true }),
  });
  frame.onload = mount;
  frame.srcdoc = buildRuntime(
    model.get('asset_base_url') as string | undefined,
    Boolean(model.get('allow_custom_assets')),
  );
  el.append(description, frame);
  return () => {
    frame.onload = null;
    cancelAnimationFrame(pending);
    for (const [name, fn] of Object.entries(listeners)) model.off(name, fn);
    dispose?.();
    frame.remove();
    description.remove();
  };
}

export default { render };
