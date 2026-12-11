/**
 * Cesium renderer implementation.
 * 3D globe visualization with terrain, imagery, GeoJSON, and 3D Tiles support.
 */

import * as Cesium from 'cesium';

import { BaseMapRenderer } from '../core/BaseMapRenderer';
import type { MapWidgetModel } from '../types/anywidget';

/**
 * Cesium 3D globe renderer.
 */
export class CesiumRenderer extends BaseMapRenderer<Cesium.Viewer> {
  private viewer: Cesium.Viewer | null = null;
  private imageryLayers: Map<string, Cesium.ImageryLayer> = new Map();
  private tilesets: Map<string, Cesium.Cesium3DTileset> = new Map();
  private dataSources: Map<string, Cesium.GeoJsonDataSource> = new Map();
  private fallbackIdCounter: number = 0;
  private asyncOpSeq: number = 0;
  private pendingAsyncOps: Map<string, number> = new Map();
  private destroyed: boolean = false;

  constructor(model: MapWidgetModel, el: HTMLElement) {
    super(model, el);
    this.registerDefaultMethods();
  }

  private beginAsyncOp(key: string): number {
    const token = ++this.asyncOpSeq;
    this.pendingAsyncOps.set(key, token);
    return token;
  }

  private isAsyncOpActive(key: string, token: number): boolean {
    return !this.destroyed && this.viewer !== null && this.pendingAsyncOps.get(key) === token;
  }

  private cancelAsyncOp(key: string): void {
    this.pendingAsyncOps.delete(key);
  }

  /**
   * Register default method handlers on BaseMapRenderer.
   */
  private registerDefaultMethods(): void {
    // Basemap/imagery
    this.registerMethod('addBasemap', this.handleAddBasemap.bind(this));
    this.registerMethod('addImageryLayer', (args, kwargs) => {
      void this.handleAddImageryLayer(args, kwargs);
    });
    this.registerMethod('removeImageryLayer', this.handleRemoveImageryLayer.bind(this));

    // Terrain
    this.registerMethod('setTerrain', this.handleSetTerrain.bind(this));
    this.registerMethod('removeTerrain', this.handleRemoveTerrain.bind(this));

    // 3D Tiles
    this.registerMethod('add3DTileset', (args, kwargs) => {
      void this.handleAdd3DTileset(args, kwargs);
    });
    this.registerMethod('remove3DTileset', this.handleRemove3DTileset.bind(this));

    // GeoJSON
    this.registerMethod('addGeoJSON', (args, kwargs) => {
      void this.handleAddGeoJSON(args, kwargs);
    });
    this.registerMethod('removeDataSource', this.handleRemoveDataSource.bind(this));

    // Camera
    this.registerMethod('flyTo', this.handleFlyTo.bind(this));
    this.registerMethod('fitBounds', this.handleFitBounds.bind(this));
    this.registerMethod('zoomTo', this.handleZoomTo.bind(this));
    this.registerMethod('setCamera', this.handleSetCamera.bind(this));
    this.registerMethod('resetView', this.handleResetView.bind(this));

    // Layer management
    this.registerMethod('setVisibility', this.handleSetVisibility.bind(this));
    this.registerMethod('setOpacity', this.handleSetOpacity.bind(this));
  }

  /**
   * Create the map instance.
   */
  protected createMap(): Cesium.Viewer {
    return this.viewer!;
  }

  /**
   * Handle changes to the center trait.
   */
  protected onCenterChange(): void {
    const newCenter = this.model.get('center');
    if (this.viewer && Array.isArray(newCenter) && newCenter.length >= 2) {
      const currentHeight = this.viewer.camera.positionCartographic.height;
      this.viewer.camera.flyTo({
        destination: Cesium.Cartesian3.fromDegrees(newCenter[0], newCenter[1], currentHeight),
      });
    }
  }

  /**
   * Handle changes to the zoom trait.
   */
  protected onZoomChange(): void {
    const zoom = this.model.get('zoom');
    if (this.viewer && typeof zoom === 'number') {
      const carto = this.viewer.camera.positionCartographic;
      const lng = Cesium.Math.toDegrees(carto.longitude);
      const lat = Cesium.Math.toDegrees(carto.latitude);
      this.viewer.camera.flyTo({
        destination: Cesium.Cartesian3.fromDegrees(lng, lat, this.zoomToHeight(zoom)),
      });
    }
  }

  /**
   * Handle changes to the style trait.
   */
  protected onStyleChange(): void {
    // Cesium does not use a MapLibre/Mapbox style URL.
  }

  /**
   * Initialize the Cesium viewer.
   */
  async initialize(): Promise<void> {
    const accessToken = (this.model.get('access_token') as string) || '';
    const center = (this.model.get('center') as [number, number]) || [0, 0];
    const zoom = (this.model.get('zoom') as number | null | undefined) ?? 2;

    if (accessToken) {
      Cesium.Ion.defaultAccessToken = accessToken;
    }

    const container = this.createMapContainer();
    const height = this.zoomToHeight(zoom);

    // Disable default Ion imagery (which fails in VS Code webviews due to CORS)
    // and add OpenStreetMap as the default base layer instead.
    this.viewer = new Cesium.Viewer(container, {
      baseLayerPicker: false,
      geocoder: false,
      homeButton: false,
      sceneModePicker: false,
      navigationHelpButton: false,
      animation: false,
      timeline: false,
      fullscreenButton: false,
      vrButton: false,
      selectionIndicator: false,
      infoBox: false,
      baseLayer: false,
    });
    this.map = this.viewer;

    const osmProvider = new Cesium.UrlTemplateImageryProvider({
      url: 'https://tile.openstreetmap.org/{z}/{x}/{y}.png',
      maximumLevel: 19,
    });
    this.viewer.imageryLayers.addImageryProvider(osmProvider);

    this.viewer.camera.setView({
      destination: Cesium.Cartesian3.fromDegrees(center[0], center[1], height),
    });

    this.isMapReady = true;
    this.setupModelListeners();
    this.processJsCalls();
    this.processPendingCalls();
  }

  /**
   * Convert zoom level to camera height.
   */
  private zoomToHeight(zoom: number): number {
    return 40000000 / Math.pow(2, zoom);
  }

  // -------------------------------------------------------------------------
  // Basemap/Imagery Handlers
  // -------------------------------------------------------------------------

  private handleAddBasemap(args: unknown[], kwargs: Record<string, unknown>): void {
    if (!this.viewer) return;

    const url = args[0] as string;
    const name = (kwargs.name as string) || 'basemap';

    const existing = this.imageryLayers.get(name);
    if (existing) {
      this.viewer.imageryLayers.remove(existing);
    }

    const imageryProvider = new Cesium.UrlTemplateImageryProvider({ url });
    const layer = this.viewer.imageryLayers.addImageryProvider(imageryProvider);
    this.imageryLayers.set(name, layer);
  }

  private async handleAddImageryLayer(_args: unknown[], kwargs: Record<string, unknown>): Promise<void> {
    if (!this.viewer) return;

    const url = kwargs.url as string;
    const name = (kwargs.name as string) || `imagery-${++this.fallbackIdCounter}`;
    const alpha = (kwargs.alpha as number) ?? 1;
    const opKey = `imagery:${name}`;
    const token = this.beginAsyncOp(opKey);

    try {
      let imageryProvider: Cesium.ImageryProvider;

      if (kwargs.type === 'wms') {
        imageryProvider = new Cesium.WebMapServiceImageryProvider({
          url,
          layers: kwargs.layers as string,
          parameters: kwargs.parameters as Record<string, string>,
        });
      } else if (kwargs.type === 'wmts') {
        imageryProvider = new Cesium.WebMapTileServiceImageryProvider({
          url,
          layer: kwargs.layer as string,
          style: (kwargs.style as string) || 'default',
          tileMatrixSetID: kwargs.tileMatrixSetID as string,
        });
      } else if (kwargs.type === 'arcgis') {
        imageryProvider = await Cesium.ArcGisMapServerImageryProvider.fromUrl(url);
      } else {
        imageryProvider = new Cesium.UrlTemplateImageryProvider({ url });
      }

      if (!this.isAsyncOpActive(opKey, token) || !this.viewer) return;

      const existing = this.imageryLayers.get(name);
      if (existing) {
        this.viewer.imageryLayers.remove(existing);
      }

      const layer = this.viewer.imageryLayers.addImageryProvider(imageryProvider);
      layer.alpha = alpha;
      this.imageryLayers.set(name, layer);
    } catch (error) {
      console.error('Error loading imagery layer:', error);
    }
  }

  private handleRemoveImageryLayer(args: unknown[], _kwargs: Record<string, unknown>): void {
    const [name] = args as [string];
    this.cancelAsyncOp(`imagery:${name}`);
    if (!this.viewer) return;

    const layer = this.imageryLayers.get(name);
    if (layer) {
      this.viewer.imageryLayers.remove(layer);
      this.imageryLayers.delete(name);
    }
  }

  // -------------------------------------------------------------------------
  // Terrain Handlers
  // -------------------------------------------------------------------------

  private handleSetTerrain(_args: unknown[], kwargs: Record<string, unknown>): void {
    if (!this.viewer) return;

    const url = kwargs.url as string;
    const requestVertexNormals = kwargs.requestVertexNormals !== false;
    const requestWaterMask = kwargs.requestWaterMask !== false;
    const token = this.beginAsyncOp('terrain');

    if (url === 'cesium-world-terrain' || !url) {
      this.viewer.scene.setTerrain(
        Cesium.Terrain.fromWorldTerrain({
          requestVertexNormals,
          requestWaterMask,
        })
      );
    } else {
      Cesium.CesiumTerrainProvider.fromUrl(url, {
        requestVertexNormals,
        requestWaterMask,
      })
        .then((terrainProvider) => {
          if (this.isAsyncOpActive('terrain', token) && this.viewer) {
            this.viewer.terrainProvider = terrainProvider;
          }
        })
        .catch((error) => {
          console.error('Error loading terrain provider:', error);
        });
    }
  }

  private handleRemoveTerrain(_args: unknown[], _kwargs: Record<string, unknown>): void {
    this.cancelAsyncOp('terrain');
    if (!this.viewer) return;
    this.viewer.terrainProvider = new Cesium.EllipsoidTerrainProvider();
  }

  // -------------------------------------------------------------------------
  // 3D Tiles Handlers
  // -------------------------------------------------------------------------

  private async handleAdd3DTileset(_args: unknown[], kwargs: Record<string, unknown>): Promise<void> {
    if (!this.viewer) return;

    const url = kwargs.url as string | number;
    const name = (kwargs.name as string) || `tileset-${++this.fallbackIdCounter}`;
    const maximumScreenSpaceError = (kwargs.maximumScreenSpaceError as number) ?? 16;
    const opKey = `tileset:${name}`;
    const token = this.beginAsyncOp(opKey);

    try {
      let tileset: Cesium.Cesium3DTileset;

      if (typeof url === 'number' || (typeof url === 'string' && /^\d+$/.test(url))) {
        tileset = await Cesium.Cesium3DTileset.fromIonAssetId(
          typeof url === 'number' ? url : parseInt(url, 10),
          { maximumScreenSpaceError }
        );
      } else {
        tileset = await Cesium.Cesium3DTileset.fromUrl(url, {
          maximumScreenSpaceError,
        });
      }

      if (!this.isAsyncOpActive(opKey, token) || !this.viewer) {
        tileset.destroy();
        return;
      }

      const existing = this.tilesets.get(name);
      if (existing) {
        this.viewer.scene.primitives.remove(existing);
      }

      this.viewer.scene.primitives.add(tileset);
      this.tilesets.set(name, tileset);

      if (kwargs.flyTo !== false) {
        this.viewer.zoomTo(tileset);
      }
    } catch (error) {
      console.error('Error loading 3D Tileset:', error);
    }
  }

  private handleRemove3DTileset(args: unknown[], _kwargs: Record<string, unknown>): void {
    const [name] = args as [string];
    this.cancelAsyncOp(`tileset:${name}`);
    if (!this.viewer) return;

    const tileset = this.tilesets.get(name);
    if (tileset) {
      this.viewer.scene.primitives.remove(tileset);
      this.tilesets.delete(name);
    }
  }

  // -------------------------------------------------------------------------
  // GeoJSON Handlers
  // -------------------------------------------------------------------------

  private async handleAddGeoJSON(_args: unknown[], kwargs: Record<string, unknown>): Promise<void> {
    if (!this.viewer) return;

    const data = kwargs.data as string | object;
    const name = (kwargs.name as string) || `geojson-${++this.fallbackIdCounter}`;
    const clampToGround = kwargs.clampToGround !== false;
    const stroke = (kwargs.stroke as string) || '#3388ff';
    const strokeWidth = (kwargs.strokeWidth as number) ?? 2;
    const fill = (kwargs.fill as string) || 'rgba(51, 136, 255, 0.5)';
    const opKey = `geojson:${name}`;
    const token = this.beginAsyncOp(opKey);

    try {
      const dataSource = await Cesium.GeoJsonDataSource.load(data, {
        stroke: Cesium.Color.fromCssColorString(stroke),
        strokeWidth,
        fill: Cesium.Color.fromCssColorString(fill),
        clampToGround,
      });

      if (!this.isAsyncOpActive(opKey, token) || !this.viewer) return;

      const existing = this.dataSources.get(name);
      if (existing) {
        this.viewer.dataSources.remove(existing);
      }

      await this.viewer.dataSources.add(dataSource);
      if (!this.isAsyncOpActive(opKey, token) || !this.viewer) {
        this.viewer?.dataSources.remove(dataSource);
        return;
      }

      this.dataSources.set(name, dataSource);

      if (kwargs.flyTo !== false) {
        this.viewer.zoomTo(dataSource);
      }
    } catch (error) {
      console.error('Error loading GeoJSON:', error);
    }
  }

  private handleRemoveDataSource(args: unknown[], _kwargs: Record<string, unknown>): void {
    const [name] = args as [string];
    this.cancelAsyncOp(`geojson:${name}`);
    if (!this.viewer) return;

    const dataSource = this.dataSources.get(name);
    if (dataSource) {
      this.viewer.dataSources.remove(dataSource);
      this.dataSources.delete(name);
    }
  }

  // -------------------------------------------------------------------------
  // Camera Handlers
  // -------------------------------------------------------------------------

  private handleFlyTo(args: unknown[], kwargs: Record<string, unknown>): void {
    if (!this.viewer) return;

    const lng = args[0] as number;
    const lat = args[1] as number;
    const height =
      (kwargs.height as number | null | undefined) ??
      (kwargs.zoom !== undefined && kwargs.zoom !== null
        ? this.zoomToHeight(kwargs.zoom as number)
        : this.viewer.camera.positionCartographic.height);
    const heading = (kwargs.heading as number | null | undefined) ?? 0;
    const pitch = (kwargs.pitch as number | null | undefined) ?? -90;
    const roll = (kwargs.roll as number | null | undefined) ?? 0;
    const duration = (kwargs.duration as number | null | undefined) ?? 2;

    this.viewer.camera.flyTo({
      destination: Cesium.Cartesian3.fromDegrees(lng, lat, height),
      orientation: {
        heading: Cesium.Math.toRadians(heading),
        pitch: Cesium.Math.toRadians(pitch),
        roll: Cesium.Math.toRadians(roll),
      },
      duration,
    });
  }

  private handleFitBounds(args: unknown[], kwargs: Record<string, unknown>): void {
    if (!this.viewer) return;
    const bounds = args[0] as [number, number, number, number] | undefined;
    if (!Array.isArray(bounds) || bounds.length < 4) return;

    const [west, south, east, north] = bounds;
    const durationMs = kwargs.duration as number | undefined;
    const duration = durationMs !== undefined ? durationMs / 1000 : 1;

    this.viewer.camera.flyTo({
      destination: Cesium.Rectangle.fromDegrees(west, south, east, north),
      duration,
    });
  }

  private handleZoomTo(_args: unknown[], kwargs: Record<string, unknown>): void {
    if (!this.viewer) return;

    const target = kwargs.target as string;
    if (!target) return;

    const dataSource = this.dataSources.get(target);
    if (dataSource) {
      this.viewer.zoomTo(dataSource);
      return;
    }

    const tileset = this.tilesets.get(target);
    if (tileset) {
      this.viewer.zoomTo(tileset);
    }
  }

  private handleSetCamera(_args: unknown[], kwargs: Record<string, unknown>): void {
    if (!this.viewer) return;

    const lng = (kwargs.longitude as number | null | undefined) ?? 0;
    const lat = (kwargs.latitude as number | null | undefined) ?? 0;
    const height = (kwargs.height as number | null | undefined) ?? 10000000;
    const heading = (kwargs.heading as number | null | undefined) ?? 0;
    const pitch = (kwargs.pitch as number | null | undefined) ?? -90;
    const roll = (kwargs.roll as number | null | undefined) ?? 0;

    this.viewer.camera.setView({
      destination: Cesium.Cartesian3.fromDegrees(lng, lat, height),
      orientation: {
        heading: Cesium.Math.toRadians(heading),
        pitch: Cesium.Math.toRadians(pitch),
        roll: Cesium.Math.toRadians(roll),
      },
    });
  }

  private handleResetView(_args: unknown[], kwargs: Record<string, unknown>): void {
    if (!this.viewer) return;
    this.viewer.camera.flyHome((kwargs.duration as number | null | undefined) ?? 2);
  }

  // -------------------------------------------------------------------------
  // Layer Management Handlers
  // -------------------------------------------------------------------------

  private handleSetVisibility(args: unknown[], _kwargs: Record<string, unknown>): void {
    if (!this.viewer) return;

    const [name, visible] = args as [string, boolean];

    const imageryLayer = this.imageryLayers.get(name);
    if (imageryLayer) {
      imageryLayer.show = visible;
      return;
    }

    const tileset = this.tilesets.get(name);
    if (tileset) {
      tileset.show = visible;
      return;
    }

    const dataSource = this.dataSources.get(name);
    if (dataSource) {
      dataSource.show = visible;
    }
  }

  private handleSetOpacity(args: unknown[], _kwargs: Record<string, unknown>): void {
    if (!this.viewer) return;

    const [name, opacity] = args as [string, number];

    const imageryLayer = this.imageryLayers.get(name);
    if (imageryLayer) {
      imageryLayer.alpha = opacity;
    }
  }

  // -------------------------------------------------------------------------
  // Cleanup
  // -------------------------------------------------------------------------

  destroy(): void {
    this.destroyed = true;
    this.pendingAsyncOps.clear();
    this.removeModelListeners();
    if (this.viewer) {
      this.viewer.destroy();
      this.viewer = null;
      this.map = null;
    }
    if (this.mapContainer && this.mapContainer.parentNode) {
      this.mapContainer.parentNode.removeChild(this.mapContainer);
      this.mapContainer = null;
    }
    this.imageryLayers.clear();
    this.tilesets.clear();
    this.dataSources.clear();
  }
}
