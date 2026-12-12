/**
 * Unit tests for the rebuilt Potree integration:
 * - PotreeRequestManager (URL parsing, Potree 2.0 header sanitization, HTTP 200 Range fallback, circuit breaker)
 * - PotreeUI (controls, callbacks, XSS escaping, visibility)
 * - PotreeViewerWidget (Z-up camera setup, material application, camera override safety, annotations, clip boxes, cleanup)
 */

import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { Box3, Color, Matrix4, Object3D, Vector3 } from 'three';
import {
  PotreeRequestManager,
  parsePointCloudUrl,
  parseByteRangeHeader,
} from '../../src/potree/PotreeRequestManager';
import { PotreeUI, formatPointCount } from '../../src/potree/PotreeUI';
import { createMockModel } from './helpers/mockModel';

const mockState = vi.hoisted(() => ({
  loadedClouds: [] as Array<{ filename: string; requestManager: unknown; pco: any }>,
  deferNextLoad: false,
  nextLoadResolver: null as ((pco: any) => void) | null,
}));

vi.mock('three', async () => {
  const actual = await vi.importActual<typeof import('three')>('three');
  class MockWebGLRenderer {
    domElement: HTMLCanvasElement;
    constructor(opts?: { canvas?: HTMLCanvasElement }) {
      this.domElement = opts?.canvas ?? document.createElement('canvas');
    }
    setSize = vi.fn();
    setPixelRatio = vi.fn();
    render = vi.fn();
    dispose = vi.fn();
  }
  return {
    ...actual,
    WebGLRenderer: MockWebGLRenderer,
  };
});

vi.mock('three/examples/jsm/controls/OrbitControls.js', async () => {
  const { Vector3: Vec3 } = await vi.importActual<typeof import('three')>('three');
  class MockOrbitControls {
    target = new Vec3();
    enableDamping = false;
    dampingFactor = 0;
    screenSpacePanning = false;
    minDistance = 0;
    maxDistance = Infinity;
    private listeners = new Map<string, Set<Function>>();
    constructor(_camera: unknown, _dom: unknown) {}
    update = vi.fn();
    dispose = vi.fn();
    addEventListener(ev: string, fn: Function) {
      if (!this.listeners.has(ev)) this.listeners.set(ev, new Set());
      this.listeners.get(ev)!.add(fn);
    }
    removeEventListener(ev: string, fn: Function) {
      this.listeners.get(ev)?.delete(fn);
    }
  }
  return { OrbitControls: MockOrbitControls };
});

vi.mock('potree-core', async () => {
  const {
    Box3: B3,
    Color: Col,
    Matrix4: M4,
    Object3D: Obj3D,
    Vector3: Vec3,
  } = await vi.importActual<typeof import('three')>('three');

  class MockPco extends Obj3D {
    disposed = false;
    numVisiblePoints = 42000;
    pcoGeometry: {
      boundingBox: Box3;
      tightBoundingBox: Box3;
      pointAttributes: { attributes: Array<{ name: string; range?: [number, number] }> };
    };
    material: {
      size: number;
      minSize: number;
      maxSize: number;
      pointSizeType: number;
      shape: number;
      pointColorType: number;
      color: Color;
      opacity: number;
      gradient: unknown;
      heightMin: number;
      heightMax: number;
      intensityRange: [number, number];
      rgbBrightness: number;
      rgbContrast: number;
      rgbGamma: number;
      inputColorEncoding: number;
      outputColorEncoding: number;
      clipMode: number;
      setClipBoxes: ReturnType<typeof vi.fn>;
    };

    constructor(offset = new Vec3(100, 200, 50)) {
      super();
      this.position.copy(offset);
      this.updateMatrix();
      this.pcoGeometry = {
        boundingBox: new B3(new Vec3(0, 0, 0), new Vec3(20, 20, 20)),
        tightBoundingBox: new B3(new Vec3(0, 0, 0), new Vec3(10, 8, 4)),
        pointAttributes: {
          attributes: [
            { name: 0 as unknown as string },
            { name: 1 as unknown as string },
            { name: 'intensity', range: [100, 5000] },
          ],
        },
      };
      this.material = {
        size: 1,
        minSize: 2,
        maxSize: 50,
        pointSizeType: 2,
        shape: 1,
        pointColorType: 0,
        color: new Col('#ffffff'),
        opacity: 1,
        gradient: null,
        heightMin: 0,
        heightMax: 1,
        intensityRange: [0, 65535],
        rgbBrightness: 0,
        rgbContrast: 0,
        rgbGamma: 1,
        inputColorEncoding: 0,
        outputColorEncoding: 0,
        clipMode: 0,
        setClipBoxes: vi.fn(),
      };
    }

    dispose = vi.fn(() => {
      this.disposed = true;
    });
  }

  class MockPotree {
    pointBudget = 1_000_000;
    loadPointCloud = vi.fn(async (filename: string, requestManager: unknown) => {
      const pco = new MockPco();
      mockState.loadedClouds.push({ filename, requestManager, pco });
      if (mockState.deferNextLoad) {
        mockState.deferNextLoad = false;
        return await new Promise<MockPco>((resolve) => {
          mockState.nextLoadResolver = resolve;
        });
      }
      return pco;
    });
    updatePointClouds = vi.fn();
    static pick = vi.fn(() => null);
  }
  class MockPotreeRenderer {
    edl: unknown;
    constructor(opts?: { edl?: unknown }) {
      this.edl = opts?.edl;
    }
    setEDL = vi.fn((opts: unknown) => {
      this.edl = opts;
    });
    render = vi.fn();
    dispose = vi.fn();
  }
  return {
    Potree: MockPotree,
    PotreeRenderer: MockPotreeRenderer,
    PointCloudOctree: MockPco,
    PointSizeType: { FIXED: 0, ATTENUATED: 1, ADAPTIVE: 2 },
    PointShape: { SQUARE: 0, CIRCLE: 1, PARABOLOID: 2 },
    PointColorType: {
      RGB: 0,
      COLOR: 1,
      DEPTH: 2,
      HEIGHT: 3,
      ELEVATION: 3,
      INTENSITY: 4,
      INTENSITY_GRADIENT: 5,
      LOD: 6,
      LEVEL_OF_DETAIL: 6,
      POINT_INDEX: 7,
      CLASSIFICATION: 8,
      RETURN_NUMBER: 9,
      SOURCE: 10,
      NORMAL: 11,
      PHONG: 12,
      RGB_HEIGHT: 13,
      COMPOSITE: 50,
    },
    ClipMode: { DISABLED: 0, CLIP_OUTSIDE: 1, CLIP_INSIDE: 2, HIGHLIGHT_INSIDE: 3 },
    createClipBox: vi.fn((size: Vector3, pos: Vector3, mode?: string) => ({
      box: new B3(),
      matrix: new M4(),
      inverse: new M4(),
      position: pos,
      size,
      mode,
    })),
    SPECTRAL: 'SPECTRAL',
    VIRIDIS: 'VIRIDIS',
    PLASMA: 'PLASMA',
    INFERNO: 'INFERNO',
    RAINBOW: 'RAINBOW',
    GRAYSCALE: 'GRAYSCALE',
    YELLOW_GREEN: 'YELLOW_GREEN',
  };
});

import { PotreeViewerWidget, type PotreeModel } from '../../src/potree/PotreeViewerWidget';

describe('PotreeRequestManager', () => {
  const originalFetch = globalThis.fetch;

  afterEach(() => {
    globalThis.fetch = originalFetch;
    vi.restoreAllMocks();
  });

  it('parses Potree 1.x, Potree 2.0, relative, query-string, and directory URLs', () => {
    expect(
      parsePointCloudUrl('https://potree.github.io/potree/pointclouds/lion/cloud.js')
    ).toEqual({
      baseUrl: 'https://potree.github.io/potree/pointclouds/lion/',
      filename: 'cloud.js',
      search: '',
    });

    expect(
      parsePointCloudUrl('https://cdn.example.com/pc/metadata.json?token=abc&v=2')
    ).toEqual({
      baseUrl: 'https://cdn.example.com/pc/',
      filename: 'metadata.json',
      search: '?token=abc&v=2',
    });

    expect(parsePointCloudUrl('https://cdn.example.com/pc/')).toEqual({
      baseUrl: 'https://cdn.example.com/pc/',
      filename: '',
      search: '',
    });

    expect(parsePointCloudUrl('data/scan/cloud.js?k=1')).toEqual({
      baseUrl: 'data/scan/',
      filename: 'cloud.js',
      search: '?k=1',
    });

    expect(() => parsePointCloudUrl('   ')).toThrow();
  });

  it('parses byte range headers cleanly', () => {
    expect(parseByteRangeHeader('bytes=0-9701')).toEqual([0, 9701]);
    expect(parseByteRangeHeader('bytes=100-200')).toEqual([100, 200]);
    expect(parseByteRangeHeader('bytes=200-100')).toBeNull();
    expect(parseByteRangeHeader('invalid')).toBeNull();
    expect(parseByteRangeHeader(null)).toBeNull();
  });

  it('preserves query string on relative getUrl() calls', async () => {
    const rm = new PotreeRequestManager('https://cdn.example.com/pc/', '?sig=xyz');
    expect(await rm.getUrl('metadata.json')).toBe('https://cdn.example.com/pc/metadata.json?sig=xyz');
    expect(await rm.getUrl('data/r/r.bin')).toBe('https://cdn.example.com/pc/data/r/r.bin?sig=xyz');
    expect(await rm.getUrl('https://other.host/file.bin')).toBe('https://other.host/file.bin');
    rm.dispose();
  });

  it('strips invalid content-type header on GET Range requests', async () => {
    const fetchMock = vi.fn(async (_url: unknown, _init?: RequestInit) => {
      return new Response(new Uint8Array([1, 2, 3, 4]), { status: 206 });
    });
    globalThis.fetch = fetchMock as unknown as typeof fetch;

    const rm = new PotreeRequestManager('https://cdn.example.com/pc/');
    const res = await rm.fetch('https://cdn.example.com/pc/octree.bin', {
      headers: {
        'content-type': 'multipart/byteranges',
        Range: 'bytes=0-3',
      },
    });

    expect(res.status).toBe(206);
    expect(fetchMock).toHaveBeenCalledTimes(1);
    const sentHeaders = fetchMock.mock.calls[0][1]?.headers as Headers;
    expect(sentHeaders.get('content-type')).toBeNull();
    expect(sentHeaders.get('range')).toBe('bytes=0-3');
    rm.dispose();
  });

  it('caches and slices full response when server ignores Range and returns HTTP 200', async () => {
    const payload = new Uint8Array([10, 20, 30, 40, 50, 60, 70, 80]);
    const fetchMock = vi.fn(async () => new Response(payload, { status: 200 }));
    globalThis.fetch = fetchMock as unknown as typeof fetch;

    const rm = new PotreeRequestManager('http://localhost:8000/pc/');
    const r1 = await rm.fetch('http://localhost:8000/pc/octree.bin', {
      headers: { Range: 'bytes=0-2' },
    });
    const r2 = await rm.fetch('http://localhost:8000/pc/octree.bin', {
      headers: { Range: 'bytes=4-6' },
    });

    expect(fetchMock).toHaveBeenCalledTimes(1);
    expect(Array.from(new Uint8Array(await r1.arrayBuffer()))).toEqual([10, 20, 30]);
    expect(Array.from(new Uint8Array(await r2.arrayBuffer()))).toEqual([50, 60, 70]);
    rm.dispose();
  });

  it('preserves Request headers and rejects out-of-EOF ranges on 200 fallback', async () => {
    const fetchMock = vi.fn(async () => new Response(new Uint8Array([10, 20, 30, 40]), { status: 200 }));
    globalThis.fetch = fetchMock as unknown as typeof fetch;

    const rm = new PotreeRequestManager('http://localhost:8000/pc/');
    const req = new Request('http://localhost:8000/pc/octree.bin', {
      headers: { Range: 'bytes=1-2', 'content-type': 'multipart/byteranges' },
    });
    const res = await rm.fetch(req);
    expect(res.status).toBe(206);
    expect(Array.from(new Uint8Array(await res.arrayBuffer()))).toEqual([20, 30]);

    const sentHeaders = fetchMock.mock.calls[0][1]?.headers as Headers;
    expect(sentHeaders.get('content-type')).toBeNull();
    expect(sentHeaders.get('range')).toBe('bytes=1-2');

    // Out-of-EOF range should throw HTTP 416 rather than returning empty HTTP 206
    await expect(
      rm.fetch('http://localhost:8000/pc/octree.bin', { headers: { Range: 'bytes=4-7' } })
    ).rejects.toThrow(/416/);
    rm.dispose();
  });

  it('circuit-breaks permanent 404 failures without hammering the server', async () => {
    const fetchMock = vi.fn(async () => new Response('Not Found', { status: 404, statusText: 'Not Found' }));
    globalThis.fetch = fetchMock as unknown as typeof fetch;
    const onError = vi.fn();

    const rm = new PotreeRequestManager('https://cdn.example.com/pc/', '', onError);
    await expect(rm.fetch('https://cdn.example.com/pc/missing.bin')).rejects.toThrow(/404/);
    await expect(rm.fetch('https://cdn.example.com/pc/missing.bin')).rejects.toThrow(/Aborted repeated fetch/);

    expect(fetchMock).toHaveBeenCalledTimes(1);
    expect(onError).toHaveBeenCalledTimes(1);
    rm.dispose();
  });

  it('retries transient HTTP 503 once instead of double-counting failure', async () => {
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(new Response('Busy', { status: 503, statusText: 'Service Unavailable' }))
      .mockResolvedValueOnce(new Response(new Uint8Array([9, 8, 7]), { status: 206 }));
    globalThis.fetch = fetchMock as unknown as typeof fetch;

    const rm = new PotreeRequestManager('https://cdn.example.com/pc/');
    await expect(
      rm.fetch('https://cdn.example.com/pc/octree.bin', { headers: { Range: 'bytes=0-2' } })
    ).rejects.toThrow(/503/);

    const retry = await rm.fetch('https://cdn.example.com/pc/octree.bin', {
      headers: { Range: 'bytes=0-2' },
    });
    expect(retry.status).toBe(206);
    expect(fetchMock).toHaveBeenCalledTimes(2);
    rm.dispose();
  });

  it('evicts rejected 200-fallback cache entries and records failure', async () => {
    const brokenResponse = {
      ok: true,
      status: 200,
      statusText: 'OK',
      headers: new Headers(),
      arrayBuffer: () => Promise.reject(new Error('stream interrupted')),
    } as unknown as Response;
    const goodResponse = new Response(new Uint8Array([1, 2, 3, 4]), { status: 200 });
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(brokenResponse)
      .mockResolvedValueOnce(goodResponse);
    globalThis.fetch = fetchMock as unknown as typeof fetch;

    const rm = new PotreeRequestManager('http://localhost:8000/pc/');
    await expect(
      rm.fetch('http://localhost:8000/pc/octree.bin', { headers: { Range: 'bytes=0-1' } })
    ).rejects.toThrow(/stream interrupted/);

    // Evicted rejected promise so a subsequent request can succeed cleanly
    const res = await rm.fetch('http://localhost:8000/pc/octree.bin', {
      headers: { Range: 'bytes=0-1' },
    });
    expect(res.status).toBe(206);
    expect(Array.from(new Uint8Array(await res.arrayBuffer()))).toEqual([1, 2]);
    rm.dispose();

    // Two consecutive body-read failures trigger the circuit breaker
    const alwaysBroken = vi.fn(async () => ({
      ok: true,
      status: 200,
      statusText: 'OK',
      headers: new Headers(),
      arrayBuffer: () => Promise.reject(new Error('stream interrupted')),
    })) as unknown as typeof fetch;
    globalThis.fetch = alwaysBroken;
    const rm2 = new PotreeRequestManager('http://localhost:8000/pc/');
    await expect(
      rm2.fetch('http://localhost:8000/pc/broken.bin', { headers: { Range: 'bytes=0-1' } })
    ).rejects.toThrow(/stream interrupted/);
    await expect(
      rm2.fetch('http://localhost:8000/pc/broken.bin', { headers: { Range: 'bytes=0-1' } })
    ).rejects.toThrow(/stream interrupted/);
    await expect(
      rm2.fetch('http://localhost:8000/pc/broken.bin', { headers: { Range: 'bytes=0-1' } })
    ).rejects.toThrow(/Aborted repeated fetch/);
    expect(alwaysBroken).toHaveBeenCalledTimes(2);
    rm2.dispose();
  });
});

describe('PotreeUI', () => {
  it('formats point counts cleanly', () => {
    expect(formatPointCount(500)).toBe('500');
    expect(formatPointCount(12_500)).toBe('12.5K');
    expect(formatPointCount(1_250_000)).toBe('1.25M');
  });

  it('escapes untrusted HTML in errors and annotations and fires callbacks', () => {
    const container = document.createElement('div');
    document.body.appendChild(container);

    const callbacks = {
      onPointBudgetChange: vi.fn(),
      onPointSizeChange: vi.fn(),
      onPointSizeTypeChange: vi.fn(),
      onPointShapeChange: vi.fn(),
      onPointColorTypeChange: vi.fn(),
      onSolidColorChange: vi.fn(),
      onGradientChange: vi.fn(),
      onEDLChange: vi.fn(),
      onBackgroundChange: vi.fn(),
      onCloudVisibilityChange: vi.fn(),
      onCloudFlyTo: vi.fn(),
      onCameraViewPreset: vi.fn(),
      onResetCamera: vi.fn(),
      onAnnotationClick: vi.fn(),
    };

    const ui = new PotreeUI(
      container,
      {
        pointBudget: 1_000_000,
        pointSize: 1.0,
        pointSizeType: 'adaptive',
        shape: 'circle',
        pointColorType: 'rgb',
        color: '#ff0000',
        gradient: 'spectral',
        edlEnabled: true,
        edlRadius: 1.4,
        edlStrength: 0.4,
        background: '#000000',
        clouds: [],
      },
      callbacks,
      true
    );

    ui.showError('<img src=x onerror=alert(1)>');
    const errorEl = container.querySelector('[data-testid="potree-error"]') as HTMLElement;
    expect(errorEl.querySelector('img')).toBeNull();
    expect(errorEl.textContent).toContain('<img src=x onerror=alert(1)>');

    ui.syncAnnotations([
      {
        id: 'a1',
        position: [1, 2, 3],
        title: '<script>evil()</script>',
        description: '<b>bold</b>',
      },
    ]);
    expect(container.querySelector('script')).toBeNull();

    // Test toolbar buttons
    (container.querySelector('[data-testid="potree-btn-top"]') as HTMLButtonElement).click();
    expect(callbacks.onCameraViewPreset).toHaveBeenCalledWith('top');

    (container.querySelector('[data-testid="potree-btn-fit"]') as HTMLButtonElement).click();
    expect(callbacks.onResetCamera).toHaveBeenCalledTimes(1);

    // Toggle drawer and change color mode
    (container.querySelector('[data-testid="potree-btn-controls"]') as HTMLButtonElement).click();
    const drawer = container.querySelector('[data-testid="potree-drawer"]') as HTMLElement;
    expect(drawer.classList.contains('open')).toBe(true);

    const colorSelect = container.querySelector('[data-testid="potree-color-mode"]') as HTMLSelectElement;
    colorSelect.value = 'elevation';
    colorSelect.dispatchEvent(new Event('change'));
    expect(callbacks.onPointColorTypeChange).toHaveBeenCalledWith('elevation');

    ui.setVisible(false);
    expect(drawer.classList.contains('open')).toBe(false);

    ui.dispose();
    container.remove();
  });
});

describe('PotreeViewerWidget', () => {
  const originalResizeObserver = globalThis.ResizeObserver;

  beforeEach(() => {
    mockState.loadedClouds.length = 0;
    mockState.deferNextLoad = false;
    mockState.nextLoadResolver = null;
    class MockResizeObserver {
      observe = vi.fn();
      unobserve = vi.fn();
      disconnect = vi.fn();
    }
    globalThis.ResizeObserver = MockResizeObserver as unknown as typeof ResizeObserver;
  });

  afterEach(() => {
    globalThis.ResizeObserver = originalResizeObserver;
  });

  function createPotreeModel(overrides: Record<string, unknown> = {}): PotreeModel {
    const base = createMockModel();
    const defaults: Record<string, unknown> = {
      width: '100%',
      height: '600px',
      point_budget: 1_000_000,
      point_size: 1.0,
      fov: 60,
      background: '#1a1a2e',
      edl_enabled: true,
      edl_radius: 1.4,
      edl_strength: 0.4,
      show_controls: true,
      point_clouds: {},
      annotations: {},
      clip_boxes: [],
      clip_mode: 'disabled',
      camera_position: [0, 0, 100],
      camera_target: [0, 0, 0],
      _js_calls: [],
      ...overrides,
    };
    for (const [k, v] of Object.entries(defaults)) {
      base.set(k, v);
    }
    return base as unknown as PotreeModel;
  }

  it('initializes with native Z-up camera and loads point cloud without X-rotation', async () => {
    const el = document.createElement('div');
    document.body.appendChild(el);
    const model = createPotreeModel();
    const widget = new PotreeViewerWidget(model, el);

    await widget.initialize();
    const pco = await widget.loadPointCloud(
      'https://potree.github.io/potree/pointclouds/lion_takanawa/cloud.js',
      'lion',
      { color: '#ff0000', shape: 'paraboloid', pointSizeType: 'fixed', size: 2.5 }
    );

    expect(pco).not.toBeNull();
    // Native Z-up: no -PI/2 rotation!
    expect(pco!.rotation.x).toBe(0);
    expect(pco!.rotation.y).toBe(0);
    expect(pco!.rotation.z).toBe(0);

    // Camera uses Z-up and framed the tight bounding box (offset 100,200,50 + size 10,8,4 => center 105,204,52)
    const cam = (widget as unknown as { camera: { up: Vector3; position: Vector3 } }).camera;
    const controls = (widget as unknown as { controls: { target: Vector3 } }).controls;
    expect(cam.up.toArray()).toEqual([0, 0, 1]);
    expect(controls.target.x).toBeCloseTo(105, 1);
    expect(controls.target.y).toBeCloseTo(204, 1);
    expect(controls.target.z).toBeCloseTo(52, 1);

    // Elevation height range uses world Z (50..54)
    expect(pco!.material.heightMin).toBeCloseTo(50, 3);
    expect(pco!.material.heightMax).toBeCloseTo(54, 3);

    // Solid color switched pointColorType to COLOR (1) and applied hex color
    expect(pco!.material.pointColorType).toBe(1);
    expect(pco!.material.color.getHexString()).toBe('ff0000');
    expect(pco!.material.shape).toBe(2);
    expect(pco!.material.pointSizeType).toBe(0);
    expect(pco!.material.size).toBe(2.5);

    widget.destroy();
    el.remove();
  });

  it('does not overwrite explicit user camera position when an async cloud finishes loading', async () => {
    const el = document.createElement('div');
    document.body.appendChild(el);
    const model = createPotreeModel();
    const widget = new PotreeViewerWidget(model, el);
    await widget.initialize();

    mockState.deferNextLoad = true;
    const loadPromise = widget.loadPointCloud('https://example.com/cloud.js', 'deferred');

    // User sets explicit camera while cloud is still loading
    widget.setCameraPosition(1, -5, 3);
    widget.setCameraTarget(0, 0, 1);
    widget.setPointCloudVisibility('deferred', false);

    // Resolve cloud load
    const loadedPco = mockState.loadedClouds[0].pco;
    mockState.nextLoadResolver!(loadedPco);
    await loadPromise;

    const cam = (widget as unknown as { camera: { position: Vector3 } }).camera;
    const controls = (widget as unknown as { controls: { target: Vector3 } }).controls;
    expect(cam.position.toArray()).toEqual([1, -5, 3]);
    expect(controls.target.toArray()).toEqual([0, 0, 1]);
    // Visibility change queued while loading was preserved!
    expect(loadedPco.visible).toBe(false);

    widget.destroy();
    el.remove();
  });

  it('disposes an in-flight point cloud if removed before load finishes', async () => {
    const el = document.createElement('div');
    document.body.appendChild(el);
    const model = createPotreeModel();
    const widget = new PotreeViewerWidget(model, el);
    await widget.initialize();

    mockState.deferNextLoad = true;
    const loadPromise = widget.loadPointCloud('https://example.com/cloud.js', 'ephemeral');
    widget.removePointCloud('ephemeral');

    const loadedPco = mockState.loadedClouds[0].pco;
    mockState.nextLoadResolver!(loadedPco);
    const res = await loadPromise;

    expect(res).toBeNull();
    expect(loadedPco.dispose).toHaveBeenCalledTimes(1);
    expect(widget.getStats().loadedClouds).toBe(0);

    widget.destroy();
    el.remove();
  });

  it('applies color modes, gradients, clip boxes, and annotations via JS calls', async () => {
    const el = document.createElement('div');
    document.body.appendChild(el);
    const model = createPotreeModel();
    const widget = new PotreeViewerWidget(model, el);
    await widget.initialize();
    const pco = await widget.loadPointCloud('https://example.com/metadata.json', 'pump');

    const trigger = (model as unknown as { trigger: (ev: string, payload: unknown) => void }).trigger;
    trigger('msg:custom', {
      type: 'js_calls_replay',
      calls: [
        { id: 1, method: 'setPointColorType', args: [], kwargs: { colorType: 'elevation' } },
        { id: 2, method: 'setGradient', args: [], kwargs: { gradient: 'viridis' } },
        { id: 3, method: 'setElevationRange', args: [], kwargs: { min: 10, max: 90 } },
        { id: 4, method: 'setOpacity', args: [], kwargs: { opacity: 0.6 } },
        {
          id: 5,
          method: 'addClipBox',
          args: [],
          kwargs: { id: 'cb1', center: [105, 204, 52], size: [5, 5, 5], mode: 'include' },
        },
        {
          id: 6,
          method: 'addAnnotation',
          args: [],
          kwargs: { id: 'ann1', position: [105, 204, 52], title: 'Center' },
        },
      ],
    });

    expect(pco!.material.pointColorType).toBe(3);
    expect(pco!.material.gradient).toBe('VIRIDIS');
    expect(pco!.material.heightMin).toBe(10);
    expect(pco!.material.heightMax).toBe(90);
    expect(pco!.material.opacity).toBe(0.6);
    expect(pco!.material.clipMode).toBe(1);
    expect(pco!.material.setClipBoxes).toHaveBeenCalled();
    expect(el.querySelector('[data-annotation-id="ann1"]')).not.toBeNull();

    trigger('msg:custom', {
      type: 'js_call',
      call: { id: 7, method: 'clearClipBoxes', args: [], kwargs: {} },
    });
    expect(pco!.material.clipMode).toBe(0);

    trigger('msg:custom', {
      type: 'js_call',
      call: { id: 8, method: 'clearAnnotations', args: [], kwargs: {} },
    });
    expect(el.querySelector('[data-annotation-id="ann1"]')).toBeNull();

    widget.destroy();
    el.remove();
  });

  it('subscribes immediately without blocking initialize() on slow initial clouds and cleans up on destroy', async () => {
    const el = document.createElement('div');
    document.body.appendChild(el);
    mockState.deferNextLoad = true;
    const model = createPotreeModel({
      point_clouds: {
        initial: {
          url: 'https://example.com/cloud.js',
          name: 'initial',
          visible: true,
          material: {},
        },
      },
    });
    const offSpy = vi.spyOn(model, 'off');
    const widget = new PotreeViewerWidget(model, el);

    // initialize() resolves immediately even while the initial cloud is still pending
    await widget.initialize();
    widget.destroy();
    expect(offSpy).toHaveBeenCalledWith('change:_js_calls', expect.any(Function));

    // Resolving the pending load after destroy() disposes the cloud cleanly
    const pendingPco = mockState.loadedClouds[0].pco;
    mockState.nextLoadResolver!(pendingPco);
    await new Promise((r) => setTimeout(r, 0));
    expect(pendingPco.dispose).toHaveBeenCalledTimes(1);
    el.remove();
  });
});
