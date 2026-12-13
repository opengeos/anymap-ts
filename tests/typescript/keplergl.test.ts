import { expect, it, vi } from 'vitest';
import kepler from '../../src/keplergl/index';
import { createMockModel } from './helpers/mockModel';

it('publishes a pending edit with the newer Python camera and ignores a config echo', () => {
  const model = createMockModel({ center: [1, 2], zoom: 3 });
  const el = document.createElement('div');
  document.body.append(el);
  const unsubscribe = vi.fn();
  vi.useFakeTimers();
  const cleanup = kepler.render({ model: model as any, el });
  try {
    // Mount a synchronous store so the camera change lands during the
    // editor debounce, independently of network and WebGL timing.
    const frame = el.querySelector('iframe')!;
    const win = frame.contentWindow!;
    win.document.body.innerHTML = '<div id="app"></div>';
    const config = {
      mapState: { longitude: 1, latitude: 2, zoom: 3 },
      visState: { layers: [{ config: { label: 'Before' } }] },
    };
    let notify = () => {};
    const store = {
      subscribe(fn: () => void) {
        notify = fn;
        return unsubscribe;
      },
      getState: () => ({ keplerGl: { map: { visState: { datasets: {} } } } }),
      dispatch: vi.fn(),
    };
    const updateMap = vi.fn();
    const processRowObject = vi.fn((rows) => rows);
    const runtime = Object.assign(win, {
      React: { createElement: vi.fn() },
      ReactDOM: {
        createRoot: () => ({ render: vi.fn(), unmount: vi.fn() }),
        flushSync: (fn: () => void) => fn(),
      },
      ReactRedux: {},
      Redux: { createStore: () => store, combineReducers: vi.fn(), applyMiddleware: vi.fn() },
      KeplerGl: {
        keplerGlReducer: { initialState: vi.fn() },
        enhanceReduxMiddleware: () => [],
        KeplerGlSchema: { getConfigToSave: () => ({ version: 'v1', config }) },
        addDataToMap: vi.fn(),
        processRowObject,
        updateMap,
      },
    });
    frame.dispatchEvent(new Event('load'));

    win.dispatchEvent(new Event('pointerdown'));
    config.visState.layers[0].config.label = 'After';
    notify();
    model.set('center', [12, 40]);
    model.set('zoom', 5);
    model.trigger('change:center');
    model.trigger('change:zoom');
    vi.advanceTimersByTime(250);

    const camera = { longitude: 12, latitude: 40, zoom: 5 };
    expect(model.get('config')).toMatchObject({ mapState: camera, visState: config.visState });
    expect(updateMap).toHaveBeenCalledWith(camera);
    model.trigger('change:config');
    vi.advanceTimersByTime(250);
    expect(updateMap).toHaveBeenCalledTimes(1);
    expect(model.save_changes).toHaveBeenCalledTimes(1);
    for (const value of [1, 1, 2]) {
      model.set('datasets', { sites: { data: [{ valueOf: value, toString: 'field' }] } });
      model.trigger('change:datasets');
      vi.advanceTimersByTime(50);
    }
    expect(processRowObject).toHaveBeenCalledTimes(2);

    win.dispatchEvent(new Event('pointerdown'));
    config.visState.layers[0].config.label = 'Pending';
    Object.assign(config.mapState, camera);
    notify();
    // Moving an output can reload its iframe without any trait changes.
    frame.dispatchEvent(new Event('load'));
    expect(processRowObject).toHaveBeenCalledTimes(3);
    expect(model.get('config')).toMatchObject({ visState: config.visState });
    expect(runtime.KeplerGl.addDataToMap).toHaveBeenLastCalledWith(
      expect.objectContaining({
        config: { version: 'v1', config: { mapState: camera, visState: config.visState } },
        datasets: [expect.objectContaining({ data: [{ valueOf: 2, toString: 'field' }] })],
      }),
    );
  } finally {
    cleanup();
    el.remove();
    vi.useRealTimers();
  }
  expect(unsubscribe).toHaveBeenCalledTimes(2);
});

it('handles zoom-only commands and replays unseen lower IDs once', () => {
  const model = createMockModel({ center: [12, 40], zoom: 3 });
  const el = document.createElement('div');
  const cleanup = kepler.render({ model: model as any, el });
  try {
    const zoom = { id: 2, method: 'flyTo', args: [], kwargs: { zoom: 8 } };
    model.trigger('msg:custom', { type: 'js_call', call: zoom });
    expect(el.textContent).toContain('Longitude 12.0000, latitude 40.0000, zoom 8');
    model.trigger('msg:custom', {
      type: 'js_calls_replay',
      calls: [
        { id: 1, method: 'addData', args: [], kwargs: { dataId: 'sites', data: [] } },
        { ...zoom, kwargs: { zoom: 9 } },
      ],
    });
    expect(el.textContent).toContain('sites');
    expect(el.textContent).toContain('zoom 8');
  } finally {
    cleanup();
  }
});

it('orders live filters after an earlier replayed config and updates the camera', () => {
  const model = createMockModel();
  model.set('_js_calls', undefined);
  const el = document.createElement('div');
  const cleanup = kepler.render({ model: model as any, el });
  try {
    expect(model.send).toHaveBeenCalledWith({
      type: 'request_replay',
      after_id: 0,
      reply_if_empty: true,
    });
    const filter = { id: 2, method: 'addFilter', kwargs: { filter: { name: ['score'] } } };
    model.trigger('msg:custom', { type: 'js_call', call: filter });
    model.trigger('msg:custom', {
      type: 'js_calls_replay',
      calls: [
        filter,
        {
          id: 1,
          method: 'setConfig',
          kwargs: {
            config: {
              mapState: { longitude: 12, latitude: 40, zoom: 5 },
              visState: { filters: [] },
            },
          },
        },
      ],
    });
    model.trigger('msg:custom', {
      type: 'js_call',
      call: { id: 3, method: 'flyTo', kwargs: { zoom: 9 } },
    });
    expect(el.textContent).toContain('Filters: score.');
    expect(el.textContent).toContain('Longitude 12.0000, latitude 40.0000, zoom 9');
  } finally {
    cleanup();
  }
});

it('ignores incomplete raw dataset commands and accepts the next valid call', () => {
  const model = createMockModel({
    _js_calls: [
      { id: 1, method: 'addData', kwargs: { data: [] } },
      { id: 2, method: 'addData', kwargs: { dataId: 'missing' } },
      { id: 3, method: 'addData', kwargs: { dataId: 'valid', data: [] } },
    ],
  });
  const el = document.createElement('div');
  const cleanup = kepler.render({ model: model as any, el });
  try {
    expect(el.textContent).toContain('valid');
    expect(el.textContent).not.toMatch(/undefined|missing/);
  } finally {
    cleanup();
  }
});

it('keeps newer config traits when the initial replay releases buffered calls', () => {
  const model = createMockModel();
  model.set('_js_calls', undefined);
  const el = document.createElement('div');
  const cleanup = kepler.render({ model: model as any, el });
  try {
    const call = { id: 1, method: 'setConfig', kwargs: { config: { visState: {} } } };
    model.trigger('msg:custom', { type: 'js_call', call });
    const old = { id: 2, method: 'addFilter', kwargs: { filter: { name: ['old'] } } };
    const layer = { id: 3, method: 'addLayer', kwargs: { layer: { type: 'arc' } } };
    model.trigger('msg:custom', { type: 'js_call', call: old });
    model.trigger('msg:custom', { type: 'js_call', call: layer });
    model.set('config', { visState: { layers: [{ type: 'point' }] } });
    model.trigger('change:config');
    const fresh = { id: 4, method: 'addFilter', kwargs: { filter: { name: ['score'] } } };
    model.trigger('msg:custom', { type: 'js_call', call: fresh });
    model.trigger('msg:custom', {
      type: 'js_calls_replay',
      calls: [call, old, layer, fresh],
    });
    expect(el.textContent).toContain('Layers: point.');
    expect(el.textContent).toContain('Filters: score.');
  } finally {
    cleanup();
  }
});

it('handles antimeridian-crossing bounds in fitBounds', () => {
  const model = createMockModel();
  model.set('_js_calls', [
    { id: 1, method: 'fitBounds', args: [[170, -10, -160, 10]], kwargs: {} },
  ]);
  const el = document.createElement('div');
  const cleanup = kepler.render({ model: model as any, el });
  try {
    expect(el.textContent).toContain('Longitude -175.0000, latitude 0.0000');
    const zoomMatch = el.textContent?.match(/zoom (\d+(?:\.\d+)?)/);
    expect(zoomMatch).not.toBeNull();
    expect(Number(zoomMatch?.[1])).toBeCloseTo(Math.log2(360 / 30), 2);
  } finally {
    cleanup();
  }
});
