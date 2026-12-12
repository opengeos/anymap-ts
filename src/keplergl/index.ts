import type { AnyModel } from '@anywidget/types';
import type { VisState, MapState } from '../types/keplergl';

// Keep React, styled-components, WebGL and Kepler's global styles local to each
// view. Only pinned dependencies go into srcdoc. Data crosses as objects.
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
  if (Array.isArray(data)) return k.processRowObject(data);
  if (data.type !== 'geojson') return data;
  const geo = data.data;
  if (geo.type === 'FeatureCollection') return k.processGeojson(geo);
  const feature = geo.type === 'Feature' ? geo : { type: 'Feature', properties: {}, geometry: geo };
  return k.processGeojson({ type: 'FeatureCollection', features: [feature] });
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
  let viewChanged = false;
  let dirty = true;
  let update: (() => void) | undefined;
  let dispose: (() => void) | undefined;
  let pending = 0;
  let syncing = false;

  // A Python mutation can deliver both a trait update and a custom message.
  // Coalesce them before dispatching so layers and filters are added once.
  function schedule() {
    const vis = config.visState;
    description.textContent = [
      ...Object.keys(datasets),
      ...(vis?.layers ?? []).map((l) => l.config?.label),
      ...(vis?.filters ?? []).map((f) => f.name?.join(', ')),
      ...center.map((v: number) => v.toFixed(4)),
      zoom,
    ].join(' ');
    if (update && !pending)
      pending = requestAnimationFrame(() => {
        pending = 0;
        update?.();
      });
  }

  let lastId = 0;
  function applyCalls(calls: Call[]) {
    for (const { id, method, args, kwargs } of calls) {
      if (id <= lastId) continue;
      lastId = id;
      const vis = config.visState ?? {};
      switch (method) {
        case 'addData':
          datasets = { ...datasets, [kwargs.dataId]: { data: kwargs.data } };
          break;
        case 'removeData':
          datasets = { ...datasets };
          delete datasets[kwargs.dataId];
          break;
        case 'setConfig':
          config = kwargs.config.config ?? kwargs.config;
          viewChanged = false;
          break;
        case 'addLayer':
        case 'addFilter': {
          const key = method === 'addLayer' ? 'layers' : 'filters';
          const item = kwargs.layer ?? kwargs.filter;
          const list = vis[key] ?? [];
          if (list.some((v) => JSON.stringify(v) === JSON.stringify(item))) continue;
          config = { ...config, visState: { ...vis, [key]: [...list, item] } };
          break;
        }
        case 'flyTo':
          center = [kwargs.lng ?? args[0], kwargs.lat ?? args[1]];
          zoom = kwargs.zoom ?? zoom;
          viewChanged = true;
          continue;
        default:
          continue;
      }
      dirty = true;
    }
    schedule();
  }

  function mount() {
    const win = frame.contentWindow as Runtime;
    const { React, ReactDOM, ReactRedux, Redux, KeplerGl: k } = win;
    const app = win.document.getElementById('app')!;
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
    function snapshot() {
      return k.KeplerGlSchema.getConfigToSave(store.getState().keplerGl.map);
    }
    function startEditing() {
      if (!edited) previous = JSON.stringify(snapshot());
      edited = true;
    }
    const inputs = ['pointerdown', 'keydown', 'wheel'];
    for (const event of inputs) win.addEventListener(event, startEditing, true);
    const unsubscribe = store.subscribe(() => {
      if (!edited || pending || !model.save_changes) return;
      clearTimeout(timer);
      timer = window.setTimeout(() => {
        const saved = snapshot();
        const serialized = JSON.stringify(saved);
        if (previous === serialized) return;
        previous = serialized;
        const local = JSON.parse(serialized);
        config = local.config;
        const { longitude, latitude, zoom: level } = saved.config.mapState;
        center = [longitude, latitude];
        zoom = level;
        syncing = true;
        try {
          model.set('center', center);
          model.set('zoom', zoom);
          model.set('config', model.get('config')?.config ? local : config);
          model.save_changes();
        } finally {
          syncing = false;
        }
      }, 200);
    });
    update = () => {
      edited = false;
      clearTimeout(timer);
      draw();
      const camera = { longitude: center[0], latitude: center[1], zoom };
      if (!dirty) {
        store.dispatch(k.updateMap(camera));
        return;
      }
      const mapState = viewChanged
        ? { ...config.mapState, ...camera }
        : { ...camera, ...config.mapState };
      const data = Object.entries(datasets).map(([id, dataset]) => ({
        info: dataset.info ?? { id, label: id },
        data: processData(k, dataset.data),
      }));
      store.dispatch(
        k.addDataToMap({
          datasets: data,
          options: { centerMap: false },
          config: { version: 'v1', config: { ...config, mapState } },
        }),
      );
      dirty = false;
    };
    dispose = () => {
      clearTimeout(timer);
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
      datasets = model.get('datasets');
      dirty = true;
      schedule();
    },
    'change:config': () => {
      if (syncing) return;
      config = getConfig();
      viewChanged = false;
      dirty = true;
      schedule();
    },
    'change:center': () => {
      if (syncing) return;
      center = model.get('center');
      viewChanged = true;
      schedule();
    },
    'change:zoom': () => {
      if (syncing) return;
      zoom = model.get('zoom');
      viewChanged = true;
      schedule();
    },
    'change:_js_calls': () => applyCalls(model.get('_js_calls') ?? []),
    'msg:custom': (msg) => {
      if (msg.type === 'js_call') applyCalls([msg.call]);
      if (msg.type === 'js_calls_replay') applyCalls(msg.calls);
    },
  };
  for (const [name, fn] of Object.entries(listeners)) model.on(name, fn);
  schedule();
  frame.onload = mount;
  frame.srcdoc = runtime;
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
