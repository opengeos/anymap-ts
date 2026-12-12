import {
  AmbientLight,
  Deck,
  DirectionalLight,
  FlyToInterpolator,
  LightingEffect,
  MapView,
  _GlobeView as GlobeView,
  type Layer,
} from '@deck.gl/core';
import { ArcLayer, BitmapLayer, GeoJsonLayer, ScatterplotLayer } from '@deck.gl/layers';
import { HeatmapLayer, HexagonLayer } from '@deck.gl/aggregation-layers';
import { TileLayer, TripsLayer } from '@deck.gl/geo-layers';

interface PointData {
  coordinates: [number, number];
  value: number;
  label: string;
}

interface ArcData {
  source: [number, number];
  target: [number, number];
  route: string;
}

interface TripData {
  waypoints: [number, number][];
  timestamps: number[];
  color: [number, number, number];
}

const BASEMAPS = [
  {
    name: 'Esri Dark Gray',
    url: 'https://server.arcgisonline.com/ArcGIS/rest/services/Canvas/World_Dark_Gray_Base/MapServer/tile/{z}/{y}/{x}',
    attribution: 'deck.gl | Tiles (C) Esri',
  },
  {
    name: 'OpenStreetMap',
    url: 'https://tile.openstreetmap.org/{z}/{x}/{y}.png',
    attribution: 'deck.gl | (C) OpenStreetMap contributors',
  },
  {
    name: 'Esri World Imagery',
    url: 'https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}',
    attribution: 'deck.gl | Tiles (C) Esri',
  },
];

function generatePoints(count = 1000): PointData[] {
  return Array.from({ length: count }, (_, i) => ({
    coordinates: [
      -122.4 + (Math.random() - 0.5) * 0.4,
      37.8 + (Math.random() - 0.5) * 0.4,
    ] as [number, number],
    value: Math.floor(Math.random() * 100) + 1,
    label: `Station #${i + 1}`,
  }));
}

function generateArcs(): ArcData[] {
  const sf: [number, number] = [-122.4194, 37.7749];
  const oakland: [number, number] = [-122.2712, 37.8044];
  const cupertino: [number, number] = [-122.0308, 37.3382];
  const sanJose: [number, number] = [-121.8853, 37.3387];
  return [
    { source: sf, target: oakland, route: 'SF -> Oakland' },
    { source: sf, target: cupertino, route: 'SF -> Cupertino' },
    { source: oakland, target: sanJose, route: 'Oakland -> San Jose' },
  ];
}

const TRIPS: TripData[] = [
  {
    waypoints: [
      [-122.45, 37.78],
      [-122.42, 37.79],
      [-122.40, 37.78],
      [-122.38, 37.80],
      [-122.35, 37.79],
    ],
    timestamps: [0, 30, 60, 90, 120],
    color: [253, 128, 93],
  },
  {
    waypoints: [
      [-122.48, 37.75],
      [-122.44, 37.76],
      [-122.41, 37.78],
      [-122.38, 37.77],
    ],
    timestamps: [15, 50, 85, 130],
    color: [0, 217, 255],
  },
];

const GEOJSON_3D = {
  type: 'FeatureCollection',
  features: [
    {
      type: 'Feature',
      geometry: {
        type: 'Polygon',
        coordinates: [
          [
            [-122.415, 37.795],
            [-122.395, 37.795],
            [-122.395, 37.780],
            [-122.415, 37.780],
            [-122.415, 37.795],
          ],
        ],
      },
      properties: { name: 'Downtown', elevation: 800 },
    },
    {
      type: 'Feature',
      geometry: {
        type: 'Polygon',
        coordinates: [
          [
            [-122.430, 37.780],
            [-122.415, 37.780],
            [-122.415, 37.765],
            [-122.430, 37.765],
            [-122.430, 37.780],
          ],
        ],
      },
      properties: { name: 'Mission', elevation: 550 },
    },
  ],
};

let points = generatePoints();
const arcs = generateArcs();
let basemapIndex = 0;
let isGlobe = false;
let activeMode: 'scatter' | 'hexagon' | 'heatmap' | 'arcs' | 'trips' | 'geojson' = 'scatter';
let tripsFrameId: number | null = null;
let tripsTime = 0;

let viewState: Record<string, unknown> = {
  longitude: -122.4,
  latitude: 37.8,
  zoom: 10,
  pitch: 0,
  bearing: 0,
};

const lightingEffect = new LightingEffect({
  ambientLight: new AmbientLight({ color: [255, 255, 255], intensity: 1.0 }),
  directionalLight: new DirectionalLight({
    color: [255, 255, 255],
    intensity: 1.5,
    direction: [-1, -3, -1],
  }),
});

function createBasemapLayer(): Layer {
  const bm = BASEMAPS[basemapIndex];
  return new TileLayer({
    id: `basemap-${basemapIndex}`,
    data: bm.url,
    minZoom: 0,
    maxZoom: 19,
    tileSize: 256,
    // eslint-disable-next-line @typescript-eslint/no-explicit-any
    renderSubLayers: (props: any) => {
      const { boundingBox } = props.tile;
      return new BitmapLayer(props, {
        data: undefined,
        image: props.data,
        bounds: [
          boundingBox[0][0],
          boundingBox[0][1],
          boundingBox[1][0],
          boundingBox[1][1],
        ],
      });
    },
  });
}

const mapEl = document.getElementById('map') as HTMLElement;

const deck = new Deck({
  parent: mapEl,
  width: '100%',
  height: '100%',
  views: new MapView({ id: 'map', repeat: true }),
  // eslint-disable-next-line @typescript-eslint/no-explicit-any
  viewState: viewState as any,
  controller: true,
  effects: [lightingEffect],
  layers: [createBasemapLayer()],
  onViewStateChange: ({ viewState: next }) => {
    viewState = { ...next };
    // eslint-disable-next-line @typescript-eslint/no-explicit-any
    deck.setProps({ viewState: viewState as any });
  },
  getTooltip: ({ object }) => {
    if (!object) return null;
    if (object.properties?.name) {
      return `${object.properties.name} (elevation: ${object.properties.elevation}m)`;
    }
    if (object.label) {
      return `${object.label}\nValue: ${object.value}`;
    }
    if (object.route) {
      return object.route;
    }
    if (Array.isArray(object.points)) {
      return `Hexbin count: ${object.points.length}`;
    }
    return null;
  },
});

function stopTripsLoop(): void {
  if (tripsFrameId !== null) {
    cancelAnimationFrame(tripsFrameId);
    tripsFrameId = null;
  }
}

function setActiveButton(id: string): void {
  document.querySelectorAll('.controls button').forEach((btn) => btn.classList.remove('active'));
  document.getElementById(id)?.classList.add('active');
}

function flyTo(patch: Record<string, unknown>): void {
  viewState = {
    ...viewState,
    ...patch,
    transitionDuration: 700,
    transitionInterpolator: new FlyToInterpolator(),
  };
  // eslint-disable-next-line @typescript-eslint/no-explicit-any
  deck.setProps({ viewState: viewState as any });
}

function buildActiveDataLayer(): Layer {
  switch (activeMode) {
    case 'hexagon':
      return new HexagonLayer<PointData>({
        id: 'hexagon',
        data: points,
        pickable: true,
        extruded: true,
        radius: 500,
        elevationScale: 15,
        getPosition: (d) => d.coordinates,
        colorRange: [
          [1, 152, 189],
          [73, 227, 206],
          [216, 254, 181],
          [254, 237, 177],
          [254, 173, 84],
          [209, 55, 78],
        ],
      });
    case 'heatmap':
      return new HeatmapLayer<PointData>({
        id: 'heatmap',
        data: points,
        radiusPixels: 50,
        intensity: 1,
        threshold: 0.05,
        getPosition: (d) => d.coordinates,
        getWeight: (d) => d.value,
      });
    case 'arcs':
      return new ArcLayer<ArcData>({
        id: 'arcs',
        data: arcs,
        pickable: true,
        getWidth: 4,
        getSourcePosition: (d) => d.source,
        getTargetPosition: (d) => d.target,
        getSourceColor: [0, 180, 255, 255],
        getTargetColor: [255, 0, 128, 255],
      });
    case 'trips':
      return new TripsLayer<TripData>({
        id: 'trips',
        data: TRIPS,
        getPath: (d) => d.waypoints,
        getTimestamps: (d) => d.timestamps,
        getColor: (d) => d.color,
        opacity: 0.9,
        widthMinPixels: 4,
        jointRounded: true,
        capRounded: true,
        trailLength: 60,
        currentTime: tripsTime,
      });
    case 'geojson':
      return new GeoJsonLayer({
        id: 'geojson-3d',
        // eslint-disable-next-line @typescript-eslint/no-explicit-any
        data: GEOJSON_3D as any,
        pickable: true,
        filled: true,
        stroked: true,
        extruded: true,
        getFillColor: [255, 110, 90, 200],
        getLineColor: [255, 255, 255, 220],
        // eslint-disable-next-line @typescript-eslint/no-explicit-any
        getElevation: (f: any) => f.properties?.elevation ?? 0,
      });
    case 'scatter':
    default:
      return new ScatterplotLayer<PointData>({
        id: 'scatterplot',
        data: points,
        pickable: true,
        opacity: 0.85,
        stroked: true,
        filled: true,
        radiusMinPixels: 3,
        radiusMaxPixels: 28,
        getPosition: (d) => d.coordinates,
        getRadius: (d) => d.value * 3,
        getFillColor: [255, 140, 0, 210],
        getLineColor: [255, 255, 255, 255],
      });
  }
}

let cachedBasemapLayer: Layer | null = null;

function updateAttribution(): void {
  const el = document.getElementById('attribution');
  if (el) {
    el.textContent = BASEMAPS[basemapIndex].attribution;
  }
}

function refreshBasemap(): void {
  cachedBasemapLayer = createBasemapLayer();
  updateAttribution();
}

function updateLayers(): void {
  if (!cachedBasemapLayer) {
    refreshBasemap();
  }
  deck.setProps({ layers: [cachedBasemapLayer!, buildActiveDataLayer()] });
}

function setMapViewMode(enableGlobe: boolean): void {
  isGlobe = enableGlobe;
  // HeatmapLayer is not supported in GlobeView; fall back to Scatterplot when enabling globe
  if (isGlobe && activeMode === 'heatmap') {
    stopTripsLoop();
    activeMode = 'scatter';
    setActiveButton('btn-scatter');
  }
  const view = isGlobe
    ? new GlobeView({ id: 'globe', resolution: 10 })
    : new MapView({ id: 'map', repeat: true });
  viewState = isGlobe
    ? { longitude: -122.4, latitude: 37.8, zoom: 2.5 }
    : { longitude: -122.4, latitude: 37.8, zoom: 10, pitch: 0, bearing: 0 };
  // eslint-disable-next-line @typescript-eslint/no-explicit-any
  deck.setProps({ views: view, viewState: viewState as any });
}

function showMode(mode: typeof activeMode, btnId: string, cameraPatch?: Record<string, unknown>): void {
  stopTripsLoop();
  // HeatmapLayer requires MapView
  if (mode === 'heatmap' && isGlobe) {
    setMapViewMode(false);
  }
  activeMode = mode;
  setActiveButton(btnId);
  if (cameraPatch && !isGlobe) {
    flyTo(cameraPatch);
  }
  updateLayers();

  if (mode === 'trips') {
    let last = performance.now();
    const tick = (now: number) => {
      const dt = (now - last) / 1000;
      last = now;
      tripsTime = (tripsTime + dt * 25) % 190;
      updateLayers();
      tripsFrameId = requestAnimationFrame(tick);
    };
    tripsFrameId = requestAnimationFrame(tick);
  }
}

document.getElementById('btn-scatter')?.addEventListener('click', () =>
  showMode('scatter', 'btn-scatter', { longitude: -122.4, latitude: 37.8, zoom: 10, pitch: 0 }),
);
document.getElementById('btn-hexagon')?.addEventListener('click', () =>
  showMode('hexagon', 'btn-hexagon', { longitude: -122.4, latitude: 37.8, zoom: 10.5, pitch: 45 }),
);
document.getElementById('btn-heatmap')?.addEventListener('click', () =>
  showMode('heatmap', 'btn-heatmap', { longitude: -122.4, latitude: 37.8, zoom: 10, pitch: 0 }),
);
document.getElementById('btn-arcs')?.addEventListener('click', () =>
  showMode('arcs', 'btn-arcs', { longitude: -122.2, latitude: 37.6, zoom: 9.2, pitch: 35 }),
);
document.getElementById('btn-trips')?.addEventListener('click', () =>
  showMode('trips', 'btn-trips', { longitude: -122.42, latitude: 37.78, zoom: 12, pitch: 30 }),
);
document.getElementById('btn-geojson')?.addEventListener('click', () =>
  showMode('geojson', 'btn-geojson', { longitude: -122.415, latitude: 37.782, zoom: 12.5, pitch: 50 }),
);

document.getElementById('btn-globe')?.addEventListener('click', () => {
  setMapViewMode(!isGlobe);
  updateLayers();
});

document.getElementById('btn-basemap')?.addEventListener('click', () => {
  basemapIndex = (basemapIndex + 1) % BASEMAPS.length;
  refreshBasemap();
  updateLayers();
});

document.getElementById('btn-regenerate')?.addEventListener('click', () => {
  points = generatePoints();
  updateLayers();
});

// Initial render
updateLayers();
