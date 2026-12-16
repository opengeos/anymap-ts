/**
 * Standalone DeckGL layer factory and accessor helpers.
 *
 * Constructs native deck.gl layer instances from serializable Python/JS specs
 * with zero MapLibre or Mapbox dependencies.
 */

import { COORDINATE_SYSTEM, type CoordinateSystem, type Layer } from '@deck.gl/core';
import { resolveTileReferrerPolicy } from '../core/BaseMapRenderer';
import {
  ArcLayer,
  BitmapLayer,
  ColumnLayer,
  GeoJsonLayer,
  GridCellLayer,
  IconLayer,
  LineLayer,
  PathLayer,
  PointCloudLayer,
  PolygonLayer,
  ScatterplotLayer,
  SolidPolygonLayer,
  TextLayer,
} from '@deck.gl/layers';
import {
  ContourLayer,
  GridLayer,
  HeatmapLayer,
  HexagonLayer,
  ScreenGridLayer,
} from '@deck.gl/aggregation-layers';
import {
  GeohashLayer,
  GreatCircleLayer,
  H3ClusterLayer,
  H3HexagonLayer,
  MVTLayer,
  QuadkeyLayer,
  S2Layer,
  TerrainLayer,
  Tile3DLayer,
  TileLayer,
  TripsLayer,
  _WMSLayer as WMSLayer,
} from '@deck.gl/geo-layers';
import { ScenegraphLayer, SimpleMeshLayer } from '@deck.gl/mesh-layers';
import { registerLoaders } from '@loaders.gl/core';
import { GLTFLoader } from '@loaders.gl/gltf';
import { OBJLoader } from '@loaders.gl/obj';

import { COGLayer, type COGSource } from '../core/cogLayer';
import { cogDecoderPool } from '../core/cogDecoderPool';

// Register 3D mesh/model loaders once
registerLoaders([GLTFLoader, OBJLoader]);

/**
 * Default inline SVG pin atlas used by IconLayer when no custom iconAtlas is provided.
 */
const DEFAULT_ICON_ATLAS =
  'data:image/svg+xml;charset=utf-8,' +
  encodeURIComponent(
    '<svg xmlns="http://www.w3.org/2000/svg" width="64" height="64" viewBox="0 0 64 64">' +
      '<path d="M32 4C20.95 4 12 12.95 12 24c0 15 20 36 20 36s20-21 20-36C52 12.95 43.05 4 32 4z" fill="#ffffff" stroke="#1f2937" stroke-width="3"/>' +
      '<circle cx="32" cy="24" r="7" fill="#1f2937"/>' +
      '</svg>',
  );

const DEFAULT_ICON_MAPPING = {
  marker: { x: 0, y: 0, width: 64, height: 64, anchorY: 60, mask: true },
};

const DEFAULT_HEATMAP_COLOR_RANGE: number[][] = [
  [255, 255, 178, 25],
  [254, 217, 118, 85],
  [254, 178, 76, 127],
  [253, 141, 60, 170],
  [240, 59, 32, 212],
  [189, 0, 38, 255],
];

const DEFAULT_AGGREGATION_COLOR_RANGE: number[][] = [
  [1, 152, 189],
  [73, 227, 206],
  [216, 254, 181],
  [254, 237, 177],
  [254, 173, 84],
  [209, 55, 78],
];

const INTERNAL_KWARG_KEYS = new Set([
  'layerType',
  'fitBounds',
  'animate',
  'animationSpeed',
  'speed',
  'attribution',
  'label',
  'name',
  'beforeId',
]);

/**
 * Resolve a coordinate system string or numeric value to a deck.gl COORDINATE_SYSTEM value.
 */
export function resolveCoordinateSystem(value: unknown): CoordinateSystem | number | undefined {
  if (typeof value === 'number' && Number.isFinite(value)) {
    return value;
  }
  if (typeof value === 'string') {
    const key = value.trim().toUpperCase().replace(/-/g, '_');
    const map: Record<string, CoordinateSystem> = {
      DEFAULT: COORDINATE_SYSTEM.DEFAULT,
      LNGLAT: COORDINATE_SYSTEM.LNGLAT,
      METER_OFFSETS: COORDINATE_SYSTEM.METER_OFFSETS,
      LNGLAT_OFFSETS: COORDINATE_SYSTEM.LNGLAT_OFFSETS,
      CARTESIAN: COORDINATE_SYSTEM.CARTESIAN,
    };
    if (key in map) {
      return map[key];
    }
  }
  return undefined;
}

/**
 * Expand `{s}` subdomain and `{r}` retina placeholders in XYZ tile URL templates.
 */
export function expandTileUrls(
  data: string | string[],
  subdomains: string[] = ['a', 'b', 'c'],
): string | string[] {
  const expandOne = (url: string): string[] => {
    const cleaned = url.replace(/\{r\}/g, '');
    if (cleaned.includes('{s}')) {
      return subdomains.map((s) => cleaned.replace(/\{s\}/g, s));
    }
    return [cleaned];
  };

  if (Array.isArray(data)) {
    return data.flatMap(expandOne);
  }
  const expanded = expandOne(data);
  return expanded.length === 1 ? expanded[0] : expanded;
}

/**
 * Parse a hex color, rgb/rgba string, or RGB/RGBA array into `[r, g, b, a]`.
 */
function tryParseCssColor(color: string): [number, number, number, number] | null {
  const trimmed = color.trim();
  const hexMatch = /^#([0-9a-f]{3}|[0-9a-f]{6}|[0-9a-f]{8})$/i.exec(trimmed);
  if (hexMatch) {
    let hex = hexMatch[1];
    if (hex.length === 3) {
      hex = hex[0] + hex[0] + hex[1] + hex[1] + hex[2] + hex[2];
    }
    const r = parseInt(hex.slice(0, 2), 16);
    const g = parseInt(hex.slice(2, 4), 16);
    const b = parseInt(hex.slice(4, 6), 16);
    const a = hex.length === 8 ? parseInt(hex.slice(6, 8), 16) : 255;
    return [r, g, b, a];
  }
  const rgbMatch =
    /^rgba?\(\s*([\d.]+)\s*,\s*([\d.]+)\s*,\s*([\d.]+)(?:\s*,\s*([\d.]+))?\s*\)$/i.exec(
      trimmed,
    );
  if (rgbMatch) {
    const alpha =
      rgbMatch[4] !== undefined
        ? Math.round(
            Number(rgbMatch[4]) <= 1
              ? Number(rgbMatch[4]) * 255
              : Number(rgbMatch[4]),
          )
        : 255;
    return [
      Number(rgbMatch[1]),
      Number(rgbMatch[2]),
      Number(rgbMatch[3]),
      alpha,
    ];
  }
  return null;
}

export function parseColorToRgba(
  color: unknown,
  fallback: [number, number, number, number] = [51, 136, 255, 220],
): [number, number, number, number] {
  if (Array.isArray(color) && color.length >= 3) {
    return [
      Number(color[0]) || 0,
      Number(color[1]) || 0,
      Number(color[2]) || 0,
      color.length >= 4 ? Number(color[3]) : 255,
    ];
  }
  if (typeof color === 'string') {
    const parsed = tryParseCssColor(color);
    if (parsed) return parsed;
  }
  return fallback;
}

/**
 * Build a deck.gl color accessor that parses CSS hex/rgb(a) color strings as
 * constant RGBA tuples while preserving field-name property lookup and
 * function/array accessors.
 */
// eslint-disable-next-line @typescript-eslint/no-explicit-any
export function makeColorAccessor(value: unknown, defaultProp: string, fallbackFn?: (d: any) => any): any {
  if (typeof value === 'string') {
    const parsed = tryParseCssColor(value);
    if (parsed) {
      return parsed;
    }
    const fieldAccessor = makeAccessor(value, defaultProp, fallbackFn);
    // eslint-disable-next-line @typescript-eslint/no-explicit-any
    return (d: any) => {
      const resolved = fieldAccessor(d);
      if (typeof resolved === 'string') {
        const parsedField = tryParseCssColor(resolved);
        if (parsedField) return parsedField;
      }
      return resolved ?? (fallbackFn ? fallbackFn(d) : undefined);
    };
  }
  return makeAccessor(value, defaultProp, fallbackFn);
}

/**
 * Build a deck.gl accessor from a field name, constant value, or function.
 *
 * When a field name string is provided, resolves `d[field]` first and falls back
 * to `d.properties[field]` (for GeoJSON Feature objects) or `d.geometry.coordinates`
 * when the requested field is `'coordinates'`.
 */
// eslint-disable-next-line @typescript-eslint/no-explicit-any
export function makeAccessor(value: unknown, defaultProp: string, fallbackFn?: (d: any) => any): any {
  if (typeof value === 'string') {
    const prop = value;
    return (d: unknown) => {
      if (d && typeof d === 'object') {
        const rec = d as Record<string, unknown>;
        if (prop in rec && rec[prop] !== undefined) {
          return rec[prop];
        }
        const props = rec.properties;
        if (props && typeof props === 'object' && prop in (props as Record<string, unknown>)) {
          return (props as Record<string, unknown>)[prop];
        }
        if (
          prop === 'coordinates' &&
          rec.geometry &&
          typeof rec.geometry === 'object' &&
          'coordinates' in (rec.geometry as Record<string, unknown>)
        ) {
          return (rec.geometry as Record<string, unknown>).coordinates;
        }
      }
      return undefined;
    };
  }
  if (typeof value === 'function') {
    return value;
  }
  if (value !== undefined && value !== null) {
    return value;
  }
  return (
    fallbackFn ||
    ((d: unknown) => {
      if (d && typeof d === 'object') {
        const rec = d as Record<string, unknown>;
        if (defaultProp in rec && rec[defaultProp] !== undefined) {
          return rec[defaultProp];
        }
        const props = rec.properties;
        if (props && typeof props === 'object' && defaultProp in (props as Record<string, unknown>)) {
          return (props as Record<string, unknown>)[defaultProp];
        }
      }
      return undefined;
    })
  );
}

/**
 * Default position accessor supporting flat dicts and GeoJSON Point features.
 */
// eslint-disable-next-line @typescript-eslint/no-explicit-any
export function defaultGetPosition(d: any): unknown {
  if (!d || typeof d !== 'object') return [0, 0];
  if (d.coordinates !== undefined) return d.coordinates;
  if (d.position !== undefined) return d.position;
  if (d.geometry?.coordinates !== undefined) return d.geometry.coordinates;
  if (d.lng !== undefined || d.longitude !== undefined) {
    return [d.lng ?? d.longitude, d.lat ?? d.latitude];
  }
  return [0, 0];
}

/**
 * Collect unknown extra kwargs to forward cleanly to deck.gl layer constructors.
 */
function pickExtraProps(
  kwargs: Record<string, unknown>,
  handledKeys: Set<string>,
): Record<string, unknown> {
  const extra: Record<string, unknown> = {};
  for (const [key, val] of Object.entries(kwargs)) {
    if (val === undefined) continue;
    if (INTERNAL_KWARG_KEYS.has(key) || handledKeys.has(key)) continue;
    extra[key] = val;
  }
  return extra;
}

export interface COGCreateCallbacks {
  onSourceLoad?: (source: COGSource) => void;
}

export interface DeckLayerCreateCallbacks extends COGCreateCallbacks {
  onDataLoad?: (data: unknown) => void;
}

let autoLayerIdSeq = 0;

/**
 * Build a native deck.gl TileLayer + BitmapLayer basemap.
 */
export function createBasemapTileLayer(
  id: string,
  url: string | string[],
  options: {
    opacity?: number;
    visible?: boolean;
    minZoom?: number;
    maxZoom?: number;
    tileSize?: number;
    maxRequests?: number;
    referrerPolicy?: ReferrerPolicy;
  } = {},
): Layer {
  const expanded = expandTileUrls(url);
  const referrerPolicy = resolveTileReferrerPolicy(options.referrerPolicy);
  return new TileLayer({
    id,
    data: expanded,
    minZoom: options.minZoom ?? 0,
    maxZoom: options.maxZoom ?? 19,
    tileSize: options.tileSize ?? 256,
    maxRequests: options.maxRequests ?? 6,
    opacity: options.opacity ?? 1,
    visible: options.visible !== false,
    pickable: false,
    // Place fetch options under `core.fetch` so deck.gl merges the tile AbortSignal
    // instead of top-level `fetch` shadowing `core.fetch`.
    loadOptions: {
      core: {
        fetch: {
          referrerPolicy,
        },
      },
    },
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

/**
 * Create a deck.gl layer instance by type name and kwargs.
 */
export function createDeckLayer(
  layerType: string,
  kwargs: Record<string, unknown>,
  callbacks?: DeckLayerCreateCallbacks,
): Layer | null {
  const id =
    (kwargs.id as string) || `${layerType.toLowerCase()}-${Date.now()}-${++autoLayerIdSeq}`;
  const visible = kwargs.visible !== false;

  switch (layerType) {
    case 'ScatterplotLayer': {
      const handled = new Set([
        'id', 'data', 'pickable', 'opacity', 'visible', 'stroked', 'filled',
        'radiusScale', 'radiusMinPixels', 'radiusMaxPixels', 'lineWidthMinPixels',
        'getPosition', 'getRadius', 'radius', 'getFillColor', 'fillColor',
        'getLineColor', 'lineColor',
      ]);
      return new ScatterplotLayer({
        ...pickExtraProps(kwargs, handled),
        id,
        data: kwargs.data as unknown[],
        visible,
        pickable: kwargs.pickable !== false,
        opacity: (kwargs.opacity as number) ?? 0.8,
        stroked: kwargs.stroked !== false,
        filled: kwargs.filled !== false,
        radiusScale: (kwargs.radiusScale as number) ?? 1,
        radiusMinPixels: (kwargs.radiusMinPixels as number) ?? 1,
        radiusMaxPixels: (kwargs.radiusMaxPixels as number) ?? 100,
        lineWidthMinPixels: (kwargs.lineWidthMinPixels as number) ?? 1,
        getPosition: makeAccessor(kwargs.getPosition, 'coordinates', defaultGetPosition),
        getRadius: makeAccessor(kwargs.getRadius ?? kwargs.radius, 'radius', () => 5),
        getFillColor: makeColorAccessor(
          kwargs.getFillColor ?? kwargs.fillColor,
          'fillColor',
          () => [51, 136, 255, 200],
        ),
        getLineColor: makeColorAccessor(
          kwargs.getLineColor ?? kwargs.lineColor,
          'lineColor',
          () => [255, 255, 255, 255],
        ),
      });
    }

    case 'ArcLayer': {
      const handled = new Set([
        'id', 'data', 'pickable', 'opacity', 'visible', 'getWidth', 'width',
        'getSourcePosition', 'getTargetPosition', 'getSourceColor', 'sourceColor',
        'getTargetColor', 'targetColor',
      ]);
      return new ArcLayer({
        ...pickExtraProps(kwargs, handled),
        id,
        data: kwargs.data as unknown[],
        visible,
        pickable: kwargs.pickable !== false,
        opacity: (kwargs.opacity as number) ?? 0.8,
        getWidth: makeAccessor(kwargs.getWidth ?? kwargs.width, 'width', () => 1),
        getSourcePosition: makeAccessor(
          kwargs.getSourcePosition,
          'source',
          (d) => d.source || d.from || d.sourcePosition,
        ),
        getTargetPosition: makeAccessor(
          kwargs.getTargetPosition,
          'target',
          (d) => d.target || d.to || d.targetPosition,
        ),
        getSourceColor: makeColorAccessor(
          kwargs.getSourceColor ?? kwargs.sourceColor,
          'sourceColor',
          () => [51, 136, 255, 255],
        ),
        getTargetColor: makeColorAccessor(
          kwargs.getTargetColor ?? kwargs.targetColor,
          'targetColor',
          () => [255, 136, 51, 255],
        ),
      });
    }

    case 'LineLayer': {
      const handled = new Set([
        'id', 'data', 'pickable', 'opacity', 'visible', 'widthMinPixels',
        'getSourcePosition', 'getTargetPosition', 'getColor', 'color', 'getWidth', 'width',
      ]);
      return new LineLayer({
        ...pickExtraProps(kwargs, handled),
        id,
        data: kwargs.data as unknown[],
        visible,
        pickable: kwargs.pickable !== false,
        opacity: (kwargs.opacity as number) ?? 0.8,
        widthMinPixels: (kwargs.widthMinPixels as number) ?? 1,
        getSourcePosition: makeAccessor(
          kwargs.getSourcePosition,
          'sourcePosition',
          (d) => d.sourcePosition || d.source || d.from,
        ),
        getTargetPosition: makeAccessor(
          kwargs.getTargetPosition,
          'targetPosition',
          (d) => d.targetPosition || d.target || d.to,
        ),
        getColor: makeColorAccessor(
          kwargs.getColor ?? kwargs.color,
          'color',
          () => [51, 136, 255, 200],
        ),
        getWidth: makeAccessor(kwargs.getWidth ?? kwargs.width, 'width', () => 1),
      });
    }

    case 'PathLayer': {
      const handled = new Set([
        'id', 'data', 'pickable', 'opacity', 'visible', 'widthScale', 'widthMinPixels',
        'getPath', 'getColor', 'color', 'getWidth', 'width',
      ]);
      return new PathLayer({
        ...pickExtraProps(kwargs, handled),
        id,
        data: kwargs.data as unknown[],
        visible,
        pickable: kwargs.pickable !== false,
        opacity: (kwargs.opacity as number) ?? 0.8,
        widthScale: (kwargs.widthScale as number) ?? 1,
        widthMinPixels: (kwargs.widthMinPixels as number) ?? 1,
        getPath: makeAccessor(kwargs.getPath, 'path', (d) => d.path || d.coordinates),
        getColor: makeColorAccessor(
          kwargs.getColor ?? kwargs.color,
          'color',
          () => [51, 136, 255, 200],
        ),
        getWidth: makeAccessor(kwargs.getWidth ?? kwargs.width, 'width', () => 1),
      });
    }

    case 'PolygonLayer': {
      const handled = new Set([
        'id', 'data', 'pickable', 'opacity', 'visible', 'stroked', 'filled',
        'extruded', 'wireframe', 'lineWidthMinPixels', 'getPolygon',
        'getElevation', 'elevation', 'getFillColor', 'fillColor',
        'getLineColor', 'lineColor', 'getLineWidth', 'lineWidth',
      ]);
      return new PolygonLayer({
        ...pickExtraProps(kwargs, handled),
        id,
        data: kwargs.data as unknown[],
        visible,
        pickable: kwargs.pickable !== false,
        opacity: (kwargs.opacity as number) ?? 0.5,
        stroked: kwargs.stroked !== false,
        filled: kwargs.filled !== false,
        extruded: (kwargs.extruded as boolean) ?? false,
        wireframe: (kwargs.wireframe as boolean) ?? false,
        lineWidthMinPixels: (kwargs.lineWidthMinPixels as number) ?? 1,
        getPolygon: makeAccessor(
          kwargs.getPolygon,
          'polygon',
          (d) => d.polygon || d.contour || d.coordinates,
        ),
        getElevation: makeAccessor(kwargs.getElevation ?? kwargs.elevation, 'elevation', () => 0),
        getFillColor: makeColorAccessor(
          kwargs.getFillColor ?? kwargs.fillColor,
          'fillColor',
          () => [51, 136, 255, 128],
        ),
        getLineColor: makeColorAccessor(
          kwargs.getLineColor ?? kwargs.lineColor,
          'lineColor',
          () => [0, 0, 255, 255],
        ),
        getLineWidth: makeAccessor(kwargs.getLineWidth ?? kwargs.lineWidth, 'lineWidth', () => 1),
      });
    }

    case 'SolidPolygonLayer': {
      const handled = new Set([
        'id', 'data', 'pickable', 'opacity', 'visible', 'filled', 'extruded',
        'wireframe', 'elevationScale', 'getPolygon', 'getFillColor', 'fillColor',
        'getLineColor', 'lineColor', 'getElevation', 'elevation',
      ]);
      return new SolidPolygonLayer({
        ...pickExtraProps(kwargs, handled),
        id,
        data: kwargs.data as unknown[],
        visible,
        pickable: kwargs.pickable !== false,
        opacity: (kwargs.opacity as number) ?? 0.8,
        filled: kwargs.filled !== false,
        extruded: (kwargs.extruded as boolean) ?? false,
        wireframe: (kwargs.wireframe as boolean) ?? false,
        elevationScale: (kwargs.elevationScale as number) ?? 1,
        getPolygon: makeAccessor(
          kwargs.getPolygon,
          'polygon',
          (d) => d.polygon || d.contour || d.coordinates,
        ),
        getFillColor: makeColorAccessor(
          kwargs.getFillColor ?? kwargs.fillColor,
          'fillColor',
          () => [51, 136, 255, 128],
        ),
        getLineColor: makeColorAccessor(
          kwargs.getLineColor ?? kwargs.lineColor,
          'lineColor',
          () => [0, 0, 0, 255],
        ),
        getElevation: makeAccessor(kwargs.getElevation ?? kwargs.elevation, 'elevation', () => 0),
      });
    }

    case 'HexagonLayer': {
      const handled = new Set([
        'id', 'data', 'pickable', 'opacity', 'visible', 'extruded', 'radius',
        'elevationScale', 'getPosition', 'colorRange',
      ]);
      return new HexagonLayer({
        ...pickExtraProps(kwargs, handled),
        id,
        data: kwargs.data as unknown[],
        visible,
        pickable: kwargs.pickable !== false,
        opacity: (kwargs.opacity as number) ?? 0.8,
        extruded: (kwargs.extruded as boolean) ?? true,
        radius: (kwargs.radius as number) ?? 1000,
        elevationScale: (kwargs.elevationScale as number) ?? 4,
        getPosition: makeAccessor(kwargs.getPosition, 'coordinates', defaultGetPosition),
        // eslint-disable-next-line @typescript-eslint/no-explicit-any
        colorRange: (kwargs.colorRange ?? DEFAULT_AGGREGATION_COLOR_RANGE) as any,
      } as Record<string, unknown>);
    }

    case 'HeatmapLayer': {
      const handled = new Set([
        'id', 'data', 'pickable', 'opacity', 'visible', 'radiusPixels',
        'intensity', 'threshold', 'getPosition', 'getWeight', 'weight', 'colorRange',
      ]);
      return new HeatmapLayer({
        ...pickExtraProps(kwargs, handled),
        id,
        data: kwargs.data as unknown[],
        visible,
        pickable: false,
        opacity: (kwargs.opacity as number) ?? 1,
        radiusPixels: (kwargs.radiusPixels as number) ?? 30,
        intensity: (kwargs.intensity as number) ?? 1,
        threshold: (kwargs.threshold as number) ?? 0.05,
        getPosition: makeAccessor(kwargs.getPosition, 'coordinates', defaultGetPosition),
        getWeight: makeAccessor(kwargs.getWeight ?? kwargs.weight, 'weight', () => 1),
        // eslint-disable-next-line @typescript-eslint/no-explicit-any
        colorRange: (kwargs.colorRange ?? DEFAULT_HEATMAP_COLOR_RANGE) as any,
      } as Record<string, unknown>);
    }

    case 'GridLayer': {
      const handled = new Set([
        'id', 'data', 'pickable', 'opacity', 'visible', 'extruded', 'cellSize',
        'elevationScale', 'getPosition', 'colorRange',
      ]);
      return new GridLayer({
        ...pickExtraProps(kwargs, handled),
        id,
        data: kwargs.data as unknown[],
        visible,
        pickable: kwargs.pickable !== false,
        opacity: (kwargs.opacity as number) ?? 0.8,
        extruded: (kwargs.extruded as boolean) ?? true,
        cellSize: (kwargs.cellSize as number) ?? 200,
        elevationScale: (kwargs.elevationScale as number) ?? 4,
        getPosition: makeAccessor(kwargs.getPosition, 'coordinates', defaultGetPosition),
        // eslint-disable-next-line @typescript-eslint/no-explicit-any
        colorRange: (kwargs.colorRange ?? DEFAULT_AGGREGATION_COLOR_RANGE) as any,
      });
    }

    case 'IconLayer': {
      const handled = new Set([
        'id', 'data', 'pickable', 'opacity', 'visible', 'iconAtlas', 'iconMapping',
        'getPosition', 'getIcon', 'getSize', 'size', 'getColor', 'color',
      ]);
      const dataArr = Array.isArray(kwargs.data) ? kwargs.data : [];
      const iconAccessor = makeAccessor(kwargs.getIcon, 'icon', (d) => d.icon || 'marker');
      const hasAutoPackDescriptors =
        !kwargs.iconAtlas &&
        !kwargs.iconMapping &&
        (typeof kwargs.getIcon === 'function' ||
          dataArr.some((row) => {
            if (!row || typeof row !== 'object') return false;
            const resolved =
              typeof iconAccessor === 'function' ? iconAccessor(row) : iconAccessor;
            return Boolean(
              resolved &&
                typeof resolved === 'object' &&
                typeof (resolved as Record<string, unknown>).url === 'string',
            );
          }));
      const useDefaultAtlas =
        !kwargs.iconAtlas && !kwargs.iconMapping && !hasAutoPackDescriptors;
      return new IconLayer({
        ...pickExtraProps(kwargs, handled),
        id,
        data: kwargs.data as unknown[],
        visible,
        pickable: kwargs.pickable !== false,
        opacity: (kwargs.opacity as number) ?? 1,
        ...(useDefaultAtlas
          ? { iconAtlas: DEFAULT_ICON_ATLAS, iconMapping: DEFAULT_ICON_MAPPING }
          : {
              ...(kwargs.iconAtlas !== undefined ? { iconAtlas: kwargs.iconAtlas as string } : {}),
              // eslint-disable-next-line @typescript-eslint/no-explicit-any
              ...(kwargs.iconMapping !== undefined ? { iconMapping: kwargs.iconMapping as any } : {}),
            }),
        getPosition: makeAccessor(kwargs.getPosition, 'coordinates', defaultGetPosition),
        getIcon: useDefaultAtlas ? () => 'marker' : iconAccessor,
        getSize: makeAccessor(kwargs.getSize ?? kwargs.size, 'size', () => 24),
        getColor: makeColorAccessor(
          kwargs.getColor ?? kwargs.color,
          'color',
          () => [255, 255, 255, 255],
        ),
      });
    }

    case 'TextLayer': {
      const handled = new Set([
        'id', 'data', 'pickable', 'opacity', 'visible', 'getPosition', 'getText',
        'getSize', 'size', 'getColor', 'color', 'getAngle', 'getTextAnchor',
        'getAlignmentBaseline',
      ]);
      return new TextLayer({
        ...pickExtraProps(kwargs, handled),
        id,
        data: kwargs.data as unknown[],
        visible,
        pickable: kwargs.pickable !== false,
        opacity: (kwargs.opacity as number) ?? 1,
        getPosition: makeAccessor(kwargs.getPosition, 'coordinates', defaultGetPosition),
        getText: makeAccessor(
          kwargs.getText,
          'text',
          (d) => String(d.text ?? d.label ?? d.name ?? ''),
        ),
        getSize: makeAccessor(kwargs.getSize ?? kwargs.size, 'size', () => 14),
        getColor: makeColorAccessor(
          kwargs.getColor ?? kwargs.color,
          'color',
          () => [255, 255, 255, 255],
        ),
        getAngle: makeAccessor(kwargs.getAngle, 'angle', () => 0),
        // eslint-disable-next-line @typescript-eslint/no-explicit-any
        getTextAnchor: (kwargs.getTextAnchor ?? 'middle') as any,
        // eslint-disable-next-line @typescript-eslint/no-explicit-any
        getAlignmentBaseline: (kwargs.getAlignmentBaseline ?? 'center') as any,
      });
    }

    case 'GeoJsonLayer': {
      const handled = new Set([
        'id', 'data', 'pickable', 'opacity', 'visible', 'stroked', 'filled',
        'extruded', 'wireframe', 'lineWidthMinPixels', 'pointRadiusMinPixels',
        'getFillColor', 'fillColor', 'getLineColor', 'lineColor',
        'getLineWidth', 'lineWidth', 'getPointRadius', 'pointRadius',
        'getElevation', 'elevation',
      ]);
      return new GeoJsonLayer({
        ...pickExtraProps(kwargs, handled),
        id,
        // eslint-disable-next-line @typescript-eslint/no-explicit-any
        data: kwargs.data as any,
        visible,
        pickable: kwargs.pickable !== false,
        opacity: (kwargs.opacity as number) ?? 0.8,
        stroked: kwargs.stroked !== false,
        filled: kwargs.filled !== false,
        extruded: (kwargs.extruded as boolean) ?? false,
        wireframe: (kwargs.wireframe as boolean) ?? false,
        lineWidthMinPixels: (kwargs.lineWidthMinPixels as number) ?? 1,
        pointRadiusMinPixels: (kwargs.pointRadiusMinPixels as number) ?? 2,
        getFillColor: makeColorAccessor(
          kwargs.getFillColor ?? kwargs.fillColor,
          'fillColor',
          () => [51, 136, 255, 128],
        ),
        getLineColor: makeColorAccessor(
          kwargs.getLineColor ?? kwargs.lineColor,
          'lineColor',
          () => [0, 0, 0, 255],
        ),
        getLineWidth: makeAccessor(kwargs.getLineWidth ?? kwargs.lineWidth, 'lineWidth', () => 1),
        getPointRadius: makeAccessor(
          kwargs.getPointRadius ?? kwargs.pointRadius,
          'pointRadius',
          () => 5,
        ),
        getElevation: makeAccessor(kwargs.getElevation ?? kwargs.elevation, 'elevation', () => 0),
        ...(callbacks?.onDataLoad ? { onDataLoad: callbacks.onDataLoad } : {}),
      });
    }

    case 'ContourLayer': {
      const handled = new Set([
        'id', 'data', 'pickable', 'opacity', 'visible', 'cellSize', 'contours',
        'getPosition', 'getWeight', 'weight',
      ]);
      return new ContourLayer({
        ...pickExtraProps(kwargs, handled),
        id,
        data: kwargs.data as unknown[],
        visible,
        pickable: kwargs.pickable !== false,
        opacity: (kwargs.opacity as number) ?? 1,
        cellSize: (kwargs.cellSize as number) ?? 200,
        // eslint-disable-next-line @typescript-eslint/no-explicit-any
        contours: (kwargs.contours as any[]) ?? [
          { threshold: 1, color: [255, 255, 255], strokeWidth: 1 },
          { threshold: 5, color: [51, 136, 255], strokeWidth: 2 },
          { threshold: 10, color: [0, 0, 255], strokeWidth: 3 },
        ],
        getPosition: makeAccessor(kwargs.getPosition, 'coordinates', defaultGetPosition),
        getWeight: makeAccessor(kwargs.getWeight ?? kwargs.weight, 'weight', () => 1),
      });
    }

    case 'ScreenGridLayer': {
      const handled = new Set([
        'id', 'data', 'pickable', 'opacity', 'visible', 'cellSizePixels',
        'getPosition', 'getWeight', 'weight', 'colorRange',
      ]);
      return new ScreenGridLayer({
        ...pickExtraProps(kwargs, handled),
        id,
        data: kwargs.data as unknown[],
        visible,
        pickable: kwargs.pickable !== false,
        opacity: (kwargs.opacity as number) ?? 0.8,
        cellSizePixels: (kwargs.cellSizePixels as number) ?? 50,
        getPosition: makeAccessor(kwargs.getPosition, 'coordinates', defaultGetPosition),
        getWeight: makeAccessor(kwargs.getWeight ?? kwargs.weight, 'weight', () => 1),
        // eslint-disable-next-line @typescript-eslint/no-explicit-any
        colorRange: (kwargs.colorRange ?? DEFAULT_HEATMAP_COLOR_RANGE) as any,
      } as Record<string, unknown>);
    }

    case 'PointCloudLayer': {
      const handled = new Set([
        'id', 'data', 'pickable', 'opacity', 'visible', 'pointSize', 'sizeUnits',
        'getPosition', 'getNormal', 'getColor', 'color', 'coordinateSystem',
        'coordinateOrigin',
      ]);
      const layerProps: Record<string, unknown> = {
        ...pickExtraProps(kwargs, handled),
        id,
        data: kwargs.data as unknown[],
        visible,
        pickable: kwargs.pickable !== false,
        opacity: (kwargs.opacity as number) ?? 1,
        pointSize: (kwargs.pointSize as number) ?? 2,
        sizeUnits: (kwargs.sizeUnits as 'pixels' | 'meters' | 'common') ?? 'pixels',
        getPosition: makeAccessor(
          kwargs.getPosition,
          'position',
          (d) => d.position || d.coordinates || [d.x, d.y, d.z],
        ),
        getNormal: makeAccessor(kwargs.getNormal, 'normal', () => [0, 0, 1]),
        getColor: makeColorAccessor(
          kwargs.getColor ?? kwargs.color,
          'color',
          () => [255, 255, 255, 255],
        ),
      };
      const coordSys = resolveCoordinateSystem(kwargs.coordinateSystem);
      if (coordSys !== undefined) {
        layerProps.coordinateSystem = coordSys;
      }
      if (kwargs.coordinateOrigin !== undefined && kwargs.coordinateOrigin !== null) {
        layerProps.coordinateOrigin = kwargs.coordinateOrigin as [number, number, number];
      }
      return new PointCloudLayer(layerProps);
    }

    case 'TripsLayer': {
      const handled = new Set([
        'id', 'data', 'pickable', 'opacity', 'visible', 'widthMinPixels',
        'trailLength', 'currentTime', 'fadeTrail', 'jointRounded', 'capRounded',
        'getPath', 'getTimestamps', 'getColor', 'color',
      ]);
      return new TripsLayer({
        ...pickExtraProps(kwargs, handled),
        id,
        data: kwargs.data as unknown[],
        visible,
        pickable: kwargs.pickable !== false,
        opacity: (kwargs.opacity as number) ?? 0.8,
        widthMinPixels: (kwargs.widthMinPixels as number) ?? 2,
        trailLength: (kwargs.trailLength as number) ?? 180,
        currentTime: (kwargs.currentTime as number) ?? 0,
        fadeTrail: (kwargs.fadeTrail as boolean) ?? true,
        jointRounded: (kwargs.jointRounded as boolean) ?? true,
        capRounded: (kwargs.capRounded as boolean) ?? true,
        getPath: makeAccessor(
          kwargs.getPath,
          'waypoints',
          (d) => d.waypoints || d.path || d.coordinates,
        ),
        getTimestamps: makeAccessor(kwargs.getTimestamps, 'timestamps', (d) => d.timestamps),
        getColor: makeColorAccessor(
          kwargs.getColor ?? kwargs.color,
          'color',
          () => [253, 128, 93],
        ),
      });
    }

    case 'BitmapLayer': {
      const handled = new Set([
        'id', 'image', 'bounds', 'opacity', 'visible', 'pickable',
        'desaturate', 'transparentColor', 'tintColor',
      ]);
      return new BitmapLayer({
        ...pickExtraProps(kwargs, handled),
        id,
        image: kwargs.image as string,
        bounds: kwargs.bounds as [number, number, number, number],
        opacity: (kwargs.opacity as number) ?? 1,
        visible,
        pickable: (kwargs.pickable as boolean) ?? false,
        desaturate: (kwargs.desaturate as number) ?? 0,
        // eslint-disable-next-line @typescript-eslint/no-explicit-any
        transparentColor: (kwargs.transparentColor ?? [0, 0, 0, 0]) as any,
        // eslint-disable-next-line @typescript-eslint/no-explicit-any
        tintColor: (kwargs.tintColor ?? [255, 255, 255]) as any,
      });
    }

    case 'ColumnLayer': {
      const handled = new Set([
        'id', 'data', 'pickable', 'opacity', 'visible', 'extruded', 'diskResolution',
        'radius', 'elevationScale', 'coverage', 'filled', 'stroked', 'wireframe',
        'getPosition', 'getFillColor', 'fillColor', 'getLineColor', 'lineColor',
        'getElevation', 'elevation',
      ]);
      return new ColumnLayer({
        ...pickExtraProps(kwargs, handled),
        id,
        data: kwargs.data as unknown[],
        visible,
        pickable: kwargs.pickable !== false,
        opacity: (kwargs.opacity as number) ?? 0.8,
        extruded: (kwargs.extruded as boolean) ?? true,
        diskResolution: (kwargs.diskResolution as number) ?? 20,
        radius: (kwargs.radius as number) ?? 1000,
        elevationScale: (kwargs.elevationScale as number) ?? 1,
        coverage: (kwargs.coverage as number) ?? 1,
        filled: kwargs.filled !== false,
        stroked: (kwargs.stroked as boolean) ?? false,
        wireframe: (kwargs.wireframe as boolean) ?? false,
        getPosition: makeAccessor(kwargs.getPosition, 'coordinates', defaultGetPosition),
        getFillColor: makeColorAccessor(
          kwargs.getFillColor ?? kwargs.fillColor,
          'fillColor',
          () => [255, 140, 0, 200],
        ),
        getLineColor: makeColorAccessor(
          kwargs.getLineColor ?? kwargs.lineColor,
          'lineColor',
          () => [0, 0, 0, 255],
        ),
        getElevation: makeAccessor(kwargs.getElevation ?? kwargs.elevation, 'elevation', () => 1000),
      });
    }

    case 'GridCellLayer': {
      const handled = new Set([
        'id', 'data', 'pickable', 'opacity', 'visible', 'extruded', 'cellSize',
        'elevationScale', 'coverage', 'getPosition', 'getColor', 'color',
        'getElevation', 'elevation',
      ]);
      return new GridCellLayer({
        ...pickExtraProps(kwargs, handled),
        id,
        data: kwargs.data as unknown[],
        visible,
        pickable: kwargs.pickable !== false,
        opacity: (kwargs.opacity as number) ?? 0.8,
        extruded: (kwargs.extruded as boolean) ?? true,
        cellSize: (kwargs.cellSize as number) ?? 200,
        elevationScale: (kwargs.elevationScale as number) ?? 1,
        coverage: (kwargs.coverage as number) ?? 1,
        getPosition: makeAccessor(kwargs.getPosition, 'coordinates', defaultGetPosition),
        getColor: makeColorAccessor(
          kwargs.getColor ?? kwargs.color,
          'color',
          () => [255, 140, 0, 200],
        ),
        getElevation: makeAccessor(kwargs.getElevation ?? kwargs.elevation, 'elevation', () => 1000),
      });
    }

    case 'TileLayer': {
      const handled = new Set([
        'id', 'data', 'minZoom', 'maxZoom', 'tileSize', 'pickable', 'visible',
        'opacity', 'renderSubLayers',
      ]);
      const data =
        kwargs.data == null ? undefined : expandTileUrls(kwargs.data as string | string[]);
      return new TileLayer({
        ...pickExtraProps(kwargs, handled),
        id,
        ...(data === undefined ? {} : { data }),
        minZoom: (kwargs.minZoom as number) ?? 0,
        maxZoom: (kwargs.maxZoom as number) ?? 19,
        tileSize: (kwargs.tileSize as number) ?? 256,
        pickable: (kwargs.pickable as boolean) ?? false,
        visible,
        opacity: (kwargs.opacity as number) ?? 1,
        // eslint-disable-next-line @typescript-eslint/no-explicit-any
        renderSubLayers: (kwargs.renderSubLayers as any) ?? ((props: any) => {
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
        }),
      });
    }

    case 'MVTLayer': {
      const handled = new Set([
        'id', 'data', 'minZoom', 'maxZoom', 'pickable', 'visible', 'opacity', 'binary',
        'getFillColor', 'fillColor', 'getLineColor', 'lineColor',
        'getLineWidth', 'lineWidth', 'getPointRadius', 'pointRadius',
        'lineWidthMinPixels', 'pointRadiusMinPixels',
      ]);
      const data =
        kwargs.data == null ? undefined : expandTileUrls(kwargs.data as string | string[]);
      return new MVTLayer({
        ...pickExtraProps(kwargs, handled),
        id,
        ...(data === undefined ? {} : { data }),
        minZoom: (kwargs.minZoom as number) ?? 0,
        maxZoom: (kwargs.maxZoom as number) ?? 14,
        pickable: kwargs.pickable !== false,
        visible,
        opacity: (kwargs.opacity as number) ?? 1,
        binary: (kwargs.binary as boolean) ?? true,
        getFillColor: makeColorAccessor(
          kwargs.getFillColor ?? kwargs.fillColor,
          'fillColor',
          () => [51, 136, 255, 128],
        ),
        getLineColor: makeColorAccessor(
          kwargs.getLineColor ?? kwargs.lineColor,
          'lineColor',
          () => [0, 0, 0, 255],
        ),
        getLineWidth: makeAccessor(kwargs.getLineWidth ?? kwargs.lineWidth, 'lineWidth', () => 1),
        getPointRadius: makeAccessor(
          kwargs.getPointRadius ?? kwargs.pointRadius,
          'pointRadius',
          () => 5,
        ),
        lineWidthMinPixels: (kwargs.lineWidthMinPixels as number) ?? 1,
        pointRadiusMinPixels: (kwargs.pointRadiusMinPixels as number) ?? 2,
      });
    }

    case 'Tile3DLayer': {
      const handled = new Set([
        'id', 'data', 'pickable', 'visible', 'opacity', 'pointSize', 'loadOptions',
        'onTilesetLoad', 'onTileLoad', 'onTileUnload', 'onTileError',
      ]);
      const layerProps: Record<string, unknown> = {
        ...pickExtraProps(kwargs, handled),
        id,
        data: kwargs.data as string,
        pickable: kwargs.pickable !== false,
        visible,
        opacity: (kwargs.opacity as number) ?? 1,
        pointSize: (kwargs.pointSize as number) ?? 1,
        loadOptions: (kwargs.loadOptions as Record<string, unknown>) ?? {},
      };
      if (typeof kwargs.onTilesetLoad === 'function') layerProps.onTilesetLoad = kwargs.onTilesetLoad;
      if (typeof kwargs.onTileLoad === 'function') layerProps.onTileLoad = kwargs.onTileLoad;
      if (typeof kwargs.onTileUnload === 'function') layerProps.onTileUnload = kwargs.onTileUnload;
      if (typeof kwargs.onTileError === 'function') layerProps.onTileError = kwargs.onTileError;
      return new Tile3DLayer(layerProps);
    }

    case 'TerrainLayer': {
      const handled = new Set([
        'id', 'elevationData', 'texture', 'meshMaxError', 'bounds',
        'elevationDecoder', 'pickable', 'visible', 'opacity', 'wireframe',
      ]);
      return new TerrainLayer({
        ...pickExtraProps(kwargs, handled),
        id,
        elevationData: kwargs.elevationData as string | string[],
        texture: kwargs.texture as string | undefined,
        meshMaxError: (kwargs.meshMaxError as number) ?? 4.0,
        bounds: kwargs.bounds as [number, number, number, number] | undefined,
        // eslint-disable-next-line @typescript-eslint/no-explicit-any
        elevationDecoder: (kwargs.elevationDecoder as any) ?? {
          rScaler: 256,
          gScaler: 1,
          bScaler: 1 / 256,
          offset: -32768,
        },
        pickable: (kwargs.pickable as boolean) ?? false,
        visible,
        opacity: (kwargs.opacity as number) ?? 1,
        wireframe: (kwargs.wireframe as boolean) ?? false,
      });
    }

    case 'GreatCircleLayer': {
      const handled = new Set([
        'id', 'data', 'pickable', 'opacity', 'visible', 'getSourcePosition',
        'getTargetPosition', 'getSourceColor', 'sourceColor', 'getTargetColor',
        'targetColor', 'getWidth', 'width', 'widthMinPixels', 'widthMaxPixels',
      ]);
      return new GreatCircleLayer({
        ...pickExtraProps(kwargs, handled),
        id,
        data: kwargs.data as unknown[],
        visible,
        pickable: kwargs.pickable !== false,
        opacity: (kwargs.opacity as number) ?? 0.8,
        getSourcePosition: makeAccessor(
          kwargs.getSourcePosition,
          'source',
          (d) => d.source || d.from || d.sourcePosition,
        ),
        getTargetPosition: makeAccessor(
          kwargs.getTargetPosition,
          'target',
          (d) => d.target || d.to || d.targetPosition,
        ),
        getSourceColor: makeColorAccessor(
          kwargs.getSourceColor ?? kwargs.sourceColor,
          'sourceColor',
          () => [51, 136, 255, 255],
        ),
        getTargetColor: makeColorAccessor(
          kwargs.getTargetColor ?? kwargs.targetColor,
          'targetColor',
          () => [255, 136, 51, 255],
        ),
        getWidth: makeAccessor(kwargs.getWidth ?? kwargs.width, 'width', () => 1),
        widthMinPixels: (kwargs.widthMinPixels as number) ?? 1,
        widthMaxPixels: (kwargs.widthMaxPixels as number) ?? Number.MAX_SAFE_INTEGER,
      });
    }

    case 'H3HexagonLayer': {
      const handled = new Set([
        'id', 'data', 'pickable', 'opacity', 'visible', 'filled', 'stroked',
        'extruded', 'wireframe', 'elevationScale', 'coverage', 'highPrecision',
        'getHexagon', 'getFillColor', 'fillColor', 'getLineColor', 'lineColor',
        'getElevation', 'elevation',
      ]);
      return new H3HexagonLayer({
        ...pickExtraProps(kwargs, handled),
        id,
        data: kwargs.data as unknown[],
        visible,
        pickable: kwargs.pickable !== false,
        opacity: (kwargs.opacity as number) ?? 0.8,
        filled: kwargs.filled !== false,
        stroked: (kwargs.stroked as boolean) ?? true,
        extruded: (kwargs.extruded as boolean) ?? false,
        wireframe: (kwargs.wireframe as boolean) ?? false,
        elevationScale: (kwargs.elevationScale as number) ?? 1,
        coverage: (kwargs.coverage as number) ?? 1,
        highPrecision: (kwargs.highPrecision as boolean) ?? false,
        getHexagon: makeAccessor(
          kwargs.getHexagon,
          'hexagon',
          (d) => d.hexagon || d.h3 || d.h3Index,
        ),
        getFillColor: makeColorAccessor(
          kwargs.getFillColor ?? kwargs.fillColor,
          'fillColor',
          () => [51, 136, 255, 128],
        ),
        getLineColor: makeColorAccessor(
          kwargs.getLineColor ?? kwargs.lineColor,
          'lineColor',
          () => [0, 0, 0, 255],
        ),
        getElevation: makeAccessor(kwargs.getElevation ?? kwargs.elevation, 'elevation', () => 0),
      });
    }

    case 'H3ClusterLayer': {
      const handled = new Set([
        'id', 'data', 'pickable', 'opacity', 'visible', 'filled', 'stroked',
        'extruded', 'elevationScale', 'getHexagons', 'getFillColor', 'fillColor',
        'getLineColor', 'lineColor', 'getLineWidth', 'lineWidth',
      ]);
      return new H3ClusterLayer({
        ...pickExtraProps(kwargs, handled),
        id,
        data: kwargs.data as unknown[],
        visible,
        pickable: kwargs.pickable !== false,
        opacity: (kwargs.opacity as number) ?? 0.8,
        filled: kwargs.filled !== false,
        stroked: (kwargs.stroked as boolean) ?? true,
        extruded: (kwargs.extruded as boolean) ?? false,
        elevationScale: (kwargs.elevationScale as number) ?? 1,
        getHexagons: makeAccessor(
          kwargs.getHexagons,
          'hexagons',
          (d) => d.hexagons || d.h3Indexes,
        ),
        getFillColor: makeColorAccessor(
          kwargs.getFillColor ?? kwargs.fillColor,
          'fillColor',
          () => [51, 136, 255, 128],
        ),
        getLineColor: makeColorAccessor(
          kwargs.getLineColor ?? kwargs.lineColor,
          'lineColor',
          () => [0, 0, 0, 255],
        ),
        getLineWidth: makeAccessor(kwargs.getLineWidth ?? kwargs.lineWidth, 'lineWidth', () => 1),
      });
    }

    case 'S2Layer': {
      const handled = new Set([
        'id', 'data', 'pickable', 'opacity', 'visible', 'filled', 'stroked',
        'extruded', 'wireframe', 'elevationScale', 'getS2Token',
        'getFillColor', 'fillColor', 'getLineColor', 'lineColor',
        'getLineWidth', 'lineWidth', 'getElevation', 'elevation',
      ]);
      return new S2Layer({
        ...pickExtraProps(kwargs, handled),
        id,
        data: kwargs.data as unknown[],
        visible,
        pickable: kwargs.pickable !== false,
        opacity: (kwargs.opacity as number) ?? 0.8,
        filled: kwargs.filled !== false,
        stroked: (kwargs.stroked as boolean) ?? true,
        extruded: (kwargs.extruded as boolean) ?? false,
        wireframe: (kwargs.wireframe as boolean) ?? false,
        elevationScale: (kwargs.elevationScale as number) ?? 1,
        getS2Token: makeAccessor(
          kwargs.getS2Token,
          's2Token',
          (d) => d.s2Token || d.token || d.s2,
        ),
        getFillColor: makeColorAccessor(
          kwargs.getFillColor ?? kwargs.fillColor,
          'fillColor',
          () => [51, 136, 255, 128],
        ),
        getLineColor: makeColorAccessor(
          kwargs.getLineColor ?? kwargs.lineColor,
          'lineColor',
          () => [0, 0, 0, 255],
        ),
        getLineWidth: makeAccessor(kwargs.getLineWidth ?? kwargs.lineWidth, 'lineWidth', () => 1),
        getElevation: makeAccessor(kwargs.getElevation ?? kwargs.elevation, 'elevation', () => 0),
      });
    }

    case 'QuadkeyLayer': {
      const handled = new Set([
        'id', 'data', 'pickable', 'opacity', 'visible', 'filled', 'stroked',
        'extruded', 'wireframe', 'elevationScale', 'getQuadkey',
        'getFillColor', 'fillColor', 'getLineColor', 'lineColor',
        'getLineWidth', 'lineWidth', 'getElevation', 'elevation',
      ]);
      return new QuadkeyLayer({
        ...pickExtraProps(kwargs, handled),
        id,
        data: kwargs.data as unknown[],
        visible,
        pickable: kwargs.pickable !== false,
        opacity: (kwargs.opacity as number) ?? 0.8,
        filled: kwargs.filled !== false,
        stroked: (kwargs.stroked as boolean) ?? true,
        extruded: (kwargs.extruded as boolean) ?? false,
        wireframe: (kwargs.wireframe as boolean) ?? false,
        elevationScale: (kwargs.elevationScale as number) ?? 1,
        getQuadkey: makeAccessor(kwargs.getQuadkey, 'quadkey', (d) => d.quadkey || d.key),
        getFillColor: makeColorAccessor(
          kwargs.getFillColor ?? kwargs.fillColor,
          'fillColor',
          () => [51, 136, 255, 128],
        ),
        getLineColor: makeColorAccessor(
          kwargs.getLineColor ?? kwargs.lineColor,
          'lineColor',
          () => [0, 0, 0, 255],
        ),
        getLineWidth: makeAccessor(kwargs.getLineWidth ?? kwargs.lineWidth, 'lineWidth', () => 1),
        getElevation: makeAccessor(kwargs.getElevation ?? kwargs.elevation, 'elevation', () => 0),
      });
    }

    case 'GeohashLayer': {
      const handled = new Set([
        'id', 'data', 'pickable', 'opacity', 'visible', 'filled', 'stroked',
        'extruded', 'wireframe', 'elevationScale', 'getGeohash',
        'getFillColor', 'fillColor', 'getLineColor', 'lineColor',
        'getLineWidth', 'lineWidth', 'getElevation', 'elevation',
      ]);
      return new GeohashLayer({
        ...pickExtraProps(kwargs, handled),
        id,
        data: kwargs.data as unknown[],
        visible,
        pickable: kwargs.pickable !== false,
        opacity: (kwargs.opacity as number) ?? 0.8,
        filled: kwargs.filled !== false,
        stroked: (kwargs.stroked as boolean) ?? true,
        extruded: (kwargs.extruded as boolean) ?? false,
        wireframe: (kwargs.wireframe as boolean) ?? false,
        elevationScale: (kwargs.elevationScale as number) ?? 1,
        getGeohash: makeAccessor(kwargs.getGeohash, 'geohash', (d) => d.geohash || d.hash),
        getFillColor: makeColorAccessor(
          kwargs.getFillColor ?? kwargs.fillColor,
          'fillColor',
          () => [51, 136, 255, 128],
        ),
        getLineColor: makeColorAccessor(
          kwargs.getLineColor ?? kwargs.lineColor,
          'lineColor',
          () => [0, 0, 0, 255],
        ),
        getLineWidth: makeAccessor(kwargs.getLineWidth ?? kwargs.lineWidth, 'lineWidth', () => 1),
        getElevation: makeAccessor(kwargs.getElevation ?? kwargs.elevation, 'elevation', () => 0),
      });
    }

    case 'WMSLayer': {
      const handled = new Set([
        'id', 'data', 'serviceType', 'layers', 'srs', 'pickable', 'visible', 'opacity',
      ]);
      return new WMSLayer({
        ...pickExtraProps(kwargs, handled),
        id,
        data: kwargs.data as string,
        serviceType: (kwargs.serviceType as 'wms' | 'auto') ?? 'wms',
        layers: kwargs.layers as string[],
        ...(kwargs.srs
          ? { srs: kwargs.srs as 'EPSG:4326' | 'EPSG:3857' | 'auto' }
          : {}),
        pickable: (kwargs.pickable as boolean) ?? false,
        visible,
        opacity: (kwargs.opacity as number) ?? 1,
      });
    }

    case 'SimpleMeshLayer': {
      const handled = new Set([
        'id', 'data', 'mesh', 'texture', 'pickable', 'opacity', 'visible',
        'sizeScale', 'wireframe', 'material', 'getPosition', 'getColor', 'color',
        'getOrientation', 'getScale', 'getTranslation',
      ]);
      const layerProps: Record<string, unknown> = {
        ...pickExtraProps(kwargs, handled),
        id,
        data: kwargs.data as unknown[],
        visible,
        pickable: kwargs.pickable !== false,
        opacity: (kwargs.opacity as number) ?? 1,
        sizeScale: (kwargs.sizeScale as number) ?? 1,
        wireframe: (kwargs.wireframe as boolean) ?? false,
        material: kwargs.material ?? true,
        getPosition: makeAccessor(kwargs.getPosition, 'coordinates', defaultGetPosition),
        getColor: makeColorAccessor(
          kwargs.getColor ?? kwargs.color,
          'color',
          () => [255, 255, 255, 255],
        ),
        getOrientation: makeAccessor(kwargs.getOrientation, 'orientation', () => [0, 0, 0]),
        getScale: makeAccessor(kwargs.getScale, 'scale', () => [1, 1, 1]),
        getTranslation: makeAccessor(kwargs.getTranslation, 'translation', () => [0, 0, 0]),
        loaders: [GLTFLoader, OBJLoader],
      };
      if (kwargs.mesh !== undefined && kwargs.mesh !== null) {
        layerProps.mesh = kwargs.mesh;
      }
      if (kwargs.texture) {
        layerProps.texture = kwargs.texture as string;
      }
      return new SimpleMeshLayer(layerProps);
    }

    case 'ScenegraphLayer': {
      const handled = new Set([
        'id', 'data', 'scenegraph', 'pickable', 'opacity', 'visible',
        'sizeScale', 'sizeMinPixels', 'sizeMaxPixels', '_lighting', '_animations',
        'getPosition', 'getColor', 'color', 'getOrientation', 'getScale',
        'getTranslation',
      ]);
      const layerProps: Record<string, unknown> = {
        ...pickExtraProps(kwargs, handled),
        id,
        data: kwargs.data as unknown[],
        visible,
        pickable: kwargs.pickable !== false,
        opacity: (kwargs.opacity as number) ?? 1,
        sizeScale: (kwargs.sizeScale as number) ?? 1,
        sizeMinPixels: (kwargs.sizeMinPixels as number) ?? 0,
        sizeMaxPixels: (kwargs.sizeMaxPixels as number) ?? Number.MAX_SAFE_INTEGER,
        _lighting: (kwargs._lighting as string) ?? 'pbr',
        getPosition: makeAccessor(kwargs.getPosition, 'coordinates', defaultGetPosition),
        getColor: makeColorAccessor(
          kwargs.getColor ?? kwargs.color,
          'color',
          () => [255, 255, 255, 255],
        ),
        getOrientation: makeAccessor(kwargs.getOrientation, 'orientation', () => [0, 0, 0]),
        getScale: makeAccessor(kwargs.getScale, 'scale', () => [1, 1, 1]),
        getTranslation: makeAccessor(kwargs.getTranslation, 'translation', () => [0, 0, 0]),
        loaders: [GLTFLoader],
      };
      if (kwargs.scenegraph !== undefined && kwargs.scenegraph !== null) {
        layerProps.scenegraph = kwargs.scenegraph;
      }
      if (kwargs._animations !== undefined) {
        layerProps._animations = kwargs._animations;
      }
      return new ScenegraphLayer(layerProps);
    }

    case 'COGLayer': {
      const handled = new Set([
        'id', 'geotiff', 'source', 'opacity', 'visible', 'debug', 'debugOpacity', 'maxError',
      ]);
      return new COGLayer({
        ...pickExtraProps(kwargs, handled),
        id,
        source: (kwargs.geotiff ?? kwargs.source) as string,
        pool: cogDecoderPool(),
        opacity: (kwargs.opacity as number) ?? 1,
        visible,
        debug: (kwargs.debug as boolean) ?? false,
        debugOpacity: (kwargs.debugOpacity as number) ?? 0.25,
        maxError: (kwargs.maxError as number) ?? 0.125,
        onSourceLoad: callbacks?.onSourceLoad,
      } as unknown as Record<string, unknown>) as unknown as Layer;
    }

    default:
      console.warn(`Unknown deck.gl layer type: ${layerType}`);
      return null;
  }
}

export const SUPPORTED_DECK_LAYER_TYPES = [
  'ScatterplotLayer',
  'ArcLayer',
  'LineLayer',
  'PathLayer',
  'PolygonLayer',
  'SolidPolygonLayer',
  'HexagonLayer',
  'HeatmapLayer',
  'GridLayer',
  'IconLayer',
  'TextLayer',
  'GeoJsonLayer',
  'ContourLayer',
  'ScreenGridLayer',
  'PointCloudLayer',
  'TripsLayer',
  'BitmapLayer',
  'ColumnLayer',
  'GridCellLayer',
  'TileLayer',
  'MVTLayer',
  'Tile3DLayer',
  'TerrainLayer',
  'GreatCircleLayer',
  'H3HexagonLayer',
  'H3ClusterLayer',
  'S2Layer',
  'QuadkeyLayer',
  'GeohashLayer',
  'WMSLayer',
  'SimpleMeshLayer',
  'ScenegraphLayer',
  'COGLayer',
] as const;
