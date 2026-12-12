/**
 * GPU-accelerated Deck.gl layer builders for zero-copy GeoArrow binary payloads.
 *
 * Kept separate from `src/core/geoarrow.ts` so pure buffer unpacking and GeoJSON
 * fallback conversions have zero runtime dependency on `@deck.gl/layers`.
 */

import { PathLayer, ScatterplotLayer, SolidPolygonLayer } from '@deck.gl/layers';
import {
  type GeoArrowPayload,
  getPickedBinaryProperties,
  toDeckBinaryPathData,
  toDeckBinaryPolygonData,
  toDeckBinaryScatterData,
} from './geoarrow';

export interface GeoArrowPickCallbacks {
  onHover?: (feature: Record<string, unknown> | null) => void;
  onClick?: (feature: Record<string, unknown>) => void;
}

/**
 * Construct a GPU-accelerated Deck.gl layer directly from any GeoArrow binary
 * payload (ScatterplotLayer, PathLayer, or SolidPolygonLayer) with zero JSON
 * geometry conversion.
 */
export function createGeoArrowDeckLayer(
  id: string,
  payload: GeoArrowPayload,
  kwargs: Record<string, unknown>,
  callbacks?: GeoArrowPickCallbacks,
): ScatterplotLayer | PathLayer | SolidPolygonLayer {
  const opacity = typeof kwargs.opacity === 'number' ? kwargs.opacity : 0.9;
  const visible = kwargs.visible !== false;
  const pickable = kwargs.pickable !== false;

  const pickProps: Record<string, unknown> = {};
  if (callbacks?.onHover) {
    let lastHoveredIndex = -1;
    pickProps.onHover = (info: { index?: number; object?: unknown }) => {
      const nextIndex = typeof info.index === 'number' && info.index >= 0 ? info.index : -1;
      if (nextIndex >= 0 && info.object === undefined) {
        info.object = getPickedBinaryProperties(payload.properties, nextIndex);
      }
      if (nextIndex === lastHoveredIndex) {
        return;
      }
      lastHoveredIndex = nextIndex;
      if (nextIndex >= 0) {
        const props =
          (info.object as Record<string, unknown> | undefined) ??
          getPickedBinaryProperties(payload.properties, nextIndex);
        callbacks.onHover!({
          layerId: id,
          id: nextIndex,
          properties: props,
        });
      } else {
        callbacks.onHover!(null);
      }
    };
  }
  if (callbacks?.onClick) {
    pickProps.onClick = (info: { index?: number; object?: unknown }) => {
      if (typeof info.index === 'number' && info.index >= 0) {
        const props = getPickedBinaryProperties(payload.properties, info.index);
        if (info.object === undefined) {
          info.object = props;
        }
        callbacks.onClick!({
          layerId: id,
          id: info.index,
          properties: props,
        });
        return true;
      }
      return false;
    };
  }

  if (payload.geometryType === 'LineString') {
    const binaryData = toDeckBinaryPathData(payload);
    return new PathLayer({
      id,
      data: binaryData as unknown as unknown[],
      opacity,
      visible,
      pickable,
      widthScale: typeof kwargs.widthScale === 'number' ? kwargs.widthScale : 1,
      widthMinPixels: typeof kwargs.widthMinPixels === 'number' ? kwargs.widthMinPixels : 1.5,
      widthMaxPixels: typeof kwargs.widthMaxPixels === 'number' ? kwargs.widthMaxPixels : 100,
      widthUnits: (kwargs.widthUnits as 'meters' | 'pixels' | 'common') || 'pixels',
      capRounded: true,
      jointRounded: true,
      ...pickProps,
    });
  }

  if (payload.geometryType === 'Polygon') {
    const binaryData = toDeckBinaryPolygonData(payload);
    return new SolidPolygonLayer({
      id,
      data: binaryData as unknown as unknown[],
      opacity,
      visible,
      pickable,
      filled: true,
      extruded: payload.extruded,
      wireframe: Boolean(kwargs.wireframe),
      elevationScale: typeof kwargs.elevationScale === 'number' ? kwargs.elevationScale : 1,
      ...pickProps,
    });
  }

  const binaryData = toDeckBinaryScatterData(payload);
  return new ScatterplotLayer({
    id,
    data: binaryData as unknown as unknown[],
    opacity,
    visible,
    pickable,
    stroked: Boolean(kwargs.stroked),
    filled: true,
    radiusScale: typeof kwargs.radiusScale === 'number' ? kwargs.radiusScale : 1,
    radiusMinPixels: typeof kwargs.radiusMinPixels === 'number' ? kwargs.radiusMinPixels : 2,
    radiusMaxPixels: typeof kwargs.radiusMaxPixels === 'number' ? kwargs.radiusMaxPixels : 100,
    radiusUnits: (kwargs.radiusUnits as 'meters' | 'pixels' | 'common') || 'pixels',
    ...pickProps,
  });
}
