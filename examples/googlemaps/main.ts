import googleMapsWidget from '@/googlemaps/index';

function createMockModel(apiKey: string) {
  const state: Record<string, unknown> = {
    center: [-122.4194, 37.7749],
    zoom: 12,
    width: '100%',
    height: '100%',
    map_type: 'roadmap',
    tilt: 0,
    heading: 0,
    map_id: '',
    map_styles: [],
    traffic_enabled: true,
    transit_enabled: false,
    bicycling_enabled: false,
    api_key: apiKey,
    _js_calls: [
      {
        id: 1,
        method: 'addMarker',
        args: [-122.4194, 37.7749],
        kwargs: { id: 'sf', title: 'San Francisco', popup: 'San Francisco, CA' },
      },
      {
        id: 2,
        method: 'addLayerControl',
        args: [],
        kwargs: { position: 'top-right' },
      },
    ],
    _js_events: [],
  };
  const listeners = new Map<string, Array<() => void>>();
  return {
    get: (k: string) => state[k],
    set: (k: string, v: unknown) => {
      state[k] = v;
    },
    save_changes: () => {},
    on: (ev: string, cb: () => void) => {
      const list = listeners.get(ev) || [];
      list.push(cb);
      listeners.set(ev, list);
    },
    off: () => {},
  };
}

const host = document.getElementById('map-host')!;
const input = document.getElementById('api-key-input') as HTMLInputElement;
const btn = document.getElementById('load-btn') as HTMLButtonElement;

let cleanup: (() => void) | null = null;
btn.addEventListener('click', () => {
  if (cleanup) cleanup();
  // eslint-disable-next-line @typescript-eslint/no-explicit-any
  cleanup = googleMapsWidget.render({ model: createMockModel(input.value) as any, el: host });
});
