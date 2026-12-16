/**
 * Cesium renderer implementation.
 * 3D globe visualization with terrain, imagery, GeoJSON, and 3D Tiles support.
 */

import * as Cesium from 'cesium';

import { BaseMapRenderer } from '../core/BaseMapRenderer';
import { AnymapLayerControl, type LayerControlEntry } from '../core/LayerControl';
import { normalizeCornerPosition } from '../core/overlayUi';
import { buildLegendElement, type LegendEntry } from '../gl/legendHelpers';
import type { MapWidgetModel } from '../types/anywidget';

/**
 * Cesium 3D globe renderer.
 */
export class CesiumRenderer extends BaseMapRenderer<Cesium.Viewer> {
  private viewer: Cesium.Viewer | null = null;
  private imageryLayers: Map<string, Cesium.ImageryLayer> = new Map();
  private tilesets: Map<string, Cesium.Cesium3DTileset> = new Map();
  private dataSources: Map<string, Cesium.DataSource> = new Map();
  private entities: Map<string, Cesium.Entity> = new Map();
  private legends: Map<string, HTMLDivElement> = new Map();
  private layerControl: AnymapLayerControl | null = null;
  private layerControlEl: HTMLDivElement | null = null;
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

  private pendingClippingPlanes: Map<string, Cesium.ClippingPlaneCollection> = new Map();
  private pendingImageryState: Map<string, { show?: boolean; alpha?: number }> = new Map();
  private pendingVisibility: Map<string, boolean> = new Map();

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

    // Extended 3D GIS, CZML/KML, glTF, entities, terrain, clock, clipping, UI
    this.registerMethod('addCZML', (args, kwargs) => {
      void this.handleAddCZML(args, kwargs);
    });
    this.registerMethod('addKML', (args, kwargs) => {
      void this.handleAddKML(args, kwargs);
    });
    this.registerMethod('addGltfModel', this.handleAddGltfModel.bind(this));
    this.registerMethod('addEntity', this.handleAddEntity.bind(this));
    this.registerMethod('removeEntity', this.handleRemoveEntity.bind(this));
    this.registerMethod('setTerrainExaggeration', this.handleSetTerrainExaggeration.bind(this));
    this.registerMethod('setClock', this.handleSetClock.bind(this));
    this.registerMethod('addClippingPlanes', this.handleAddClippingPlanes.bind(this));
    this.registerMethod('removeClippingPlanes', this.handleRemoveClippingPlanes.bind(this));
    this.registerMethod('addLayerControl', this.handleAddLayerControl.bind(this));
    this.registerMethod('removeLayerControl', this.handleRemoveLayerControl.bind(this));
    this.registerMethod('addLegend', this.handleAddLegend.bind(this));
    this.registerMethod('removeLegend', this.handleRemoveLegend.bind(this));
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
    // and add key-free Esri World Imagery (which also works under Colab's
    // Referrer-Policy: no-referrer, unlike tile.openstreetmap.org).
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

    const defaultImageryProvider = new Cesium.UrlTemplateImageryProvider({
      url: 'https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}',
      maximumLevel: 19,
      credit:
        'Tiles © Esri, Source: Esri, Maxar, Earthstar Geographics, and the GIS User Community',
    });
    this.viewer.imageryLayers.addImageryProvider(defaultImageryProvider);

    this.viewer.camera.setView({
      destination: Cesium.Cartesian3.fromDegrees(center[0], center[1], height),
    });

    // Sync user camera movements back to current_center / current_zoom traits
    this.viewer.camera.moveEnd.addEventListener(() => {
      if (!this.viewer || this.destroyed) return;
      try {
        const carto = this.viewer.camera.positionCartographic;
        if (!carto) return;
        const lng = Cesium.Math.toDegrees(carto.longitude);
        const lat = Cesium.Math.toDegrees(carto.latitude);
        const h = Math.max(1, carto.height);
        const z = Math.max(0, Math.min(22, Math.log2(40000000 / h)));
        this.model.set('current_center', [lng, lat]);
        this.model.set('current_zoom', z);
        if (typeof this.viewer.camera.computeViewRectangle === 'function') {
          const rect = this.viewer.camera.computeViewRectangle();
          if (rect) {
            const bounds: [number, number, number, number] = [
              Cesium.Math.toDegrees(rect.west),
              Cesium.Math.toDegrees(rect.south),
              Cesium.Math.toDegrees(rect.east),
              Cesium.Math.toDegrees(rect.north),
            ];
            this.model.set('current_bounds', bounds);
            this.model.set('viewport_bounds', bounds);
          }
        }
        this.model.save_changes();
      } catch {
        // Ignore camera sync errors during teardown
      }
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
    this.refreshLayerControl();
  }

  private async handleAddImageryLayer(_args: unknown[], kwargs: Record<string, unknown>): Promise<void> {
    if (!this.viewer) return;

    const url = kwargs.url as string;
    const name = (kwargs.name as string) || `imagery-${++this.fallbackIdCounter}`;
    const alpha = (kwargs.alpha as number) ?? 1;
    const opKey = `imagery:${name}`;
    const token = this.beginAsyncOp(opKey);
    this.pendingImageryState.delete(name);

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
      } else if (kwargs.type === 'single_tile') {
        const bounds = kwargs.bounds as [number, number, number, number] | undefined;
        const options: Cesium.SingleTileImageryProvider.fromUrlOptions = {};
        if (Array.isArray(bounds) && bounds.length === 4) {
          options.rectangle = Cesium.Rectangle.fromDegrees(
            bounds[0],
            bounds[1],
            bounds[2],
            bounds[3]
          );
        }
        imageryProvider = await Cesium.SingleTileImageryProvider.fromUrl(url, options);
      } else {
        imageryProvider = new Cesium.UrlTemplateImageryProvider({ url });
      }

      if (!this.isAsyncOpActive(opKey, token) || !this.viewer) return;
      this.pendingAsyncOps.delete(opKey);

      const existing = this.imageryLayers.get(name);
      if (existing) {
        this.viewer.imageryLayers.remove(existing);
      }

      const layer = this.viewer.imageryLayers.addImageryProvider(imageryProvider);
      const pending = this.pendingImageryState.get(name);
      this.pendingImageryState.delete(name);
      layer.alpha = pending?.alpha !== undefined ? pending.alpha : alpha;
      if (pending?.show !== undefined) {
        layer.show = pending.show;
      }
      this.imageryLayers.set(name, layer);
      this.refreshLayerControl();
    } catch (error) {
      if (this.pendingAsyncOps.get(opKey) === token) {
        this.pendingAsyncOps.delete(opKey);
        this.pendingImageryState.delete(name);
      }
      console.error('Error loading imagery layer:', error);
    }
  }

  private handleRemoveImageryLayer(args: unknown[], _kwargs: Record<string, unknown>): void {
    const [name] = args as [string];
    this.cancelAsyncOp(`imagery:${name}`);
    this.pendingImageryState.delete(name);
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
    const initialVisible = kwargs.visible !== false;
    this.pendingVisibility.delete(name);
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

      const effectiveVisible = this.pendingVisibility.has(name)
        ? this.pendingVisibility.get(name)!
        : initialVisible;
      this.pendingVisibility.delete(name);
      tileset.show = effectiveVisible;

      this.viewer.scene.primitives.add(tileset);
      this.tilesets.set(name, tileset);
      this.refreshLayerControl();
      const pendingClip = this.pendingClippingPlanes.get(name);
      if (pendingClip) {
        tileset.clippingPlanes = pendingClip;
        this.pendingClippingPlanes.delete(name);
      }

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
    this.pendingVisibility.delete(name);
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
    const initialVisible = kwargs.visible !== false;
    this.pendingVisibility.delete(name);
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

      const effectiveVisible = this.pendingVisibility.has(name)
        ? this.pendingVisibility.get(name)!
        : initialVisible;
      this.pendingVisibility.delete(name);
      dataSource.show = effectiveVisible;

      this.dataSources.set(name, dataSource);
      this.refreshLayerControl();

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
    this.cancelAsyncOp(`datasource:${name}`);
    this.pendingVisibility.delete(name);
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
    const hasPendingImagery = this.pendingAsyncOps.has(`imagery:${name}`);
    if (imageryLayer) {
      imageryLayer.show = visible;
    }
    if (hasPendingImagery) {
      const pending = this.pendingImageryState.get(name) ?? {};
      pending.show = visible;
      this.pendingImageryState.set(name, pending);
    }
    if (imageryLayer || hasPendingImagery) {
      this.refreshLayerControl();
      return;
    }

    if (
      this.pendingAsyncOps.has(`tileset:${name}`) ||
      this.pendingAsyncOps.has(`geojson:${name}`) ||
      this.pendingAsyncOps.has(`datasource:${name}`)
    ) {
      this.pendingVisibility.set(name, visible);
    }

    const tileset = this.tilesets.get(name);
    if (tileset) {
      tileset.show = visible;
      this.refreshLayerControl();
      return;
    }

    const dataSource = this.dataSources.get(name);
    if (dataSource) {
      dataSource.show = visible;
      this.refreshLayerControl();
      return;
    }

    const entity = this.entities.get(name);
    if (entity) {
      entity.show = visible;
      this.refreshLayerControl();
    }
  }

  private handleSetOpacity(args: unknown[], _kwargs: Record<string, unknown>): void {
    if (!this.viewer) return;

    const [name, opacity] = args as [string, number];

    const imageryLayer = this.imageryLayers.get(name);
    if (imageryLayer) {
      imageryLayer.alpha = opacity;
    }

    if (this.pendingAsyncOps.has(`imagery:${name}`)) {
      const pending = this.pendingImageryState.get(name) ?? {};
      pending.alpha = opacity;
      this.pendingImageryState.set(name, pending);
    }
    this.refreshLayerControl();
  }

  // -------------------------------------------------------------------------
  // Extended 3D GIS Handlers (CZML, KML, glTF, Entities, Terrain, Clock, UI)
  // -------------------------------------------------------------------------

  private async handleAddCZML(_args: unknown[], kwargs: Record<string, unknown>): Promise<void> {
    if (!this.viewer) return;
    const source = kwargs.source as string | Record<string, unknown>[];
    const name = (kwargs.name as string) || `czml-${++this.fallbackIdCounter}`;
    const initialVisible = kwargs.visible !== false;
    this.pendingVisibility.delete(name);
    const opKey = `datasource:${name}`;
    const token = this.beginAsyncOp(opKey);
    try {
      const ds = await Cesium.CzmlDataSource.load(source);
      if (!this.isAsyncOpActive(opKey, token) || !this.viewer) return;
      const existing = this.dataSources.get(name);
      if (existing) {
        this.viewer.dataSources.remove(existing);
      }
      await this.viewer.dataSources.add(ds);
      if (!this.isAsyncOpActive(opKey, token) || !this.viewer) {
        this.viewer?.dataSources.remove(ds);
        return;
      }
      const effectiveVisible = this.pendingVisibility.has(name)
        ? this.pendingVisibility.get(name)!
        : initialVisible;
      this.pendingVisibility.delete(name);
      ds.show = effectiveVisible;
      this.dataSources.set(name, ds);
      if (kwargs.flyTo) {
        await this.viewer.zoomTo(ds);
      }
      this.refreshLayerControl();
    } catch (err) {
      console.error('Failed to load CZML:', err);
    }
  }

  private async handleAddKML(_args: unknown[], kwargs: Record<string, unknown>): Promise<void> {
    if (!this.viewer) return;
    const source = kwargs.source as string;
    const name = (kwargs.name as string) || `kml-${++this.fallbackIdCounter}`;
    const initialVisible = kwargs.visible !== false;
    this.pendingVisibility.delete(name);
    const opKey = `datasource:${name}`;
    const token = this.beginAsyncOp(opKey);
    try {
      const ds = await Cesium.KmlDataSource.load(source, {
        camera: this.viewer.scene.camera,
        canvas: this.viewer.scene.canvas,
        clampToGround: kwargs.clampToGround !== false,
      });
      if (!this.isAsyncOpActive(opKey, token) || !this.viewer) return;
      const existing = this.dataSources.get(name);
      if (existing) {
        this.viewer.dataSources.remove(existing);
      }
      await this.viewer.dataSources.add(ds);
      if (!this.isAsyncOpActive(opKey, token) || !this.viewer) {
        this.viewer?.dataSources.remove(ds);
        return;
      }
      const effectiveVisible = this.pendingVisibility.has(name)
        ? this.pendingVisibility.get(name)!
        : initialVisible;
      this.pendingVisibility.delete(name);
      ds.show = effectiveVisible;
      this.dataSources.set(name, ds);
      if (kwargs.flyTo) {
        await this.viewer.zoomTo(ds);
      }
      this.refreshLayerControl();
    } catch (err) {
      console.error('Failed to load KML:', err);
    }
  }

  private handleAddGltfModel(_args: unknown[], kwargs: Record<string, unknown>): void {
    if (!this.viewer) return;
    const url = kwargs.url as string;
    const lng = Number(kwargs.lng ?? 0);
    const lat = Number(kwargs.lat ?? 0);
    const height = Number(kwargs.height ?? 0);
    const scale = Number(kwargs.scale ?? 1.0);
    const heading = Cesium.Math.toRadians(Number(kwargs.heading ?? 0));
    const pitch = Cesium.Math.toRadians(Number(kwargs.pitch ?? 0));
    const roll = Cesium.Math.toRadians(Number(kwargs.roll ?? 0));
    const minimumPixelSize = Number(kwargs.minimumPixelSize ?? 64);
    const name = (kwargs.name as string) || `gltf-${++this.fallbackIdCounter}`;

    const position = Cesium.Cartesian3.fromDegrees(lng, lat, height);
    const hpr = new Cesium.HeadingPitchRoll(heading, pitch, roll);
    const orientation = Cesium.Transforms.headingPitchRollQuaternion(position, hpr);

    const entity = this.viewer.entities.add({
      id: name,
      name,
      position,
      orientation,
      model: {
        uri: url,
        scale,
        minimumPixelSize,
      },
    });
    this.entities.set(name, entity);
    if (kwargs.flyTo) {
      void this.viewer.zoomTo(entity);
    }
    this.refreshLayerControl();
  }

  private handleAddEntity(_args: unknown[], kwargs: Record<string, unknown>): void {
    if (!this.viewer) return;
    const id = (kwargs.id as string) || `entity-${++this.fallbackIdCounter}`;
    const entityType = String(kwargs.entityType || 'point').toLowerCase();
    const lng = Number(kwargs.lng ?? 0);
    const lat = Number(kwargs.lat ?? 0);
    const height = Number(kwargs.height ?? 0);
    const color = Cesium.Color.fromCssColorString(String(kwargs.color || '#3388ff'));
    const position = Cesium.Cartesian3.fromDegrees(lng, lat, height);

    const opts: Cesium.Entity.ConstructorOptions = {
      id,
      name: (kwargs.label as string) || id,
      position,
    };

    if (entityType === 'box') {
      const dims = (kwargs.dimensions as number[] | undefined) || [100, 100, 100];
      opts.box = {
        dimensions: new Cesium.Cartesian3(dims[0] ?? 100, dims[1] ?? 100, dims[2] ?? 100),
        material: color,
      };
    } else if (entityType === 'cylinder') {
      opts.cylinder = {
        length: Number(kwargs.length ?? 200),
        topRadius: Number(kwargs.topRadius ?? 50),
        bottomRadius: Number(kwargs.bottomRadius ?? 50),
        material: color,
      };
    } else if (entityType === 'ellipsoid') {
      const radii = (kwargs.radii as number[] | undefined) || [100, 100, 100];
      opts.ellipsoid = {
        radii: new Cesium.Cartesian3(radii[0] ?? 100, radii[1] ?? 100, radii[2] ?? 100),
        material: color,
      };
    } else {
      opts.point = {
        pixelSize: Number(kwargs.pixelSize ?? 10),
        color,
        outlineColor: Cesium.Color.WHITE,
        outlineWidth: 2,
      };
    }

    if (kwargs.label) {
      opts.label = {
        text: String(kwargs.label),
        font: '13px sans-serif',
        pixelOffset: new Cesium.Cartesian2(0, -18),
      };
    }

    const entity = this.viewer.entities.add(opts);
    this.entities.set(id, entity);
    this.refreshLayerControl();
  }

  private handleRemoveEntity(args: unknown[], _kwargs: Record<string, unknown>): void {
    if (!this.viewer) return;
    const [name] = args as [string];
    const ent = this.entities.get(name);
    if (ent) {
      this.viewer.entities.remove(ent);
      this.entities.delete(name);
      this.refreshLayerControl();
    }
  }

  private handleSetTerrainExaggeration(_args: unknown[], kwargs: Record<string, unknown>): void {
    if (!this.viewer) return;
    const scene = this.viewer.scene as unknown as Record<string, number>;
    scene.verticalExaggeration = Number(kwargs.exaggeration ?? 1.0);
    scene.verticalExaggerationRelativeHeight = Number(kwargs.relativeHeight ?? 0.0);
  }

  private handleSetClock(_args: unknown[], kwargs: Record<string, unknown>): void {
    if (!this.viewer) return;
    const clock = this.viewer.clock;
    if (kwargs.startTime) {
      clock.startTime = Cesium.JulianDate.fromIso8601(String(kwargs.startTime));
    }
    if (kwargs.stopTime) {
      clock.stopTime = Cesium.JulianDate.fromIso8601(String(kwargs.stopTime));
    }
    if (kwargs.currentTime) {
      clock.currentTime = Cesium.JulianDate.fromIso8601(String(kwargs.currentTime));
    }
    if (typeof kwargs.multiplier === 'number') {
      clock.multiplier = kwargs.multiplier;
    }
    if (typeof kwargs.shouldAnimate === 'boolean') {
      clock.shouldAnimate = kwargs.shouldAnimate;
    }
  }

  private handleAddClippingPlanes(_args: unknown[], kwargs: Record<string, unknown>): void {
    if (!this.viewer) return;
    const target = String(kwargs.target || 'globe');
    const rawPlanes = (kwargs.planes as Array<{ normal: number[]; distance: number }>) || [];
    const planes = rawPlanes.map(
      (p) =>
        new Cesium.ClippingPlane(
          new Cesium.Cartesian3(p.normal[0] ?? 0, p.normal[1] ?? 0, p.normal[2] ?? -1),
          Number(p.distance ?? 0),
        ),
    );
    const collection = new Cesium.ClippingPlaneCollection({
      planes,
      edgeColor: Cesium.Color.fromCssColorString(String(kwargs.edgeColor || '#ffffff')),
      edgeWidth: Number(kwargs.edgeWidth ?? 1.0),
    });

    if (target === 'globe') {
      this.viewer.scene.globe.clippingPlanes = collection;
    } else {
      const tileset = this.tilesets.get(target);
      if (tileset) {
        tileset.clippingPlanes = collection;
        this.pendingClippingPlanes.delete(target);
      } else {
        this.pendingClippingPlanes.set(target, collection);
      }
    }
  }

  private handleRemoveClippingPlanes(_args: unknown[], kwargs: Record<string, unknown>): void {
    if (!this.viewer) return;
    const target = String(kwargs.target || 'globe');
    if (target === 'globe') {
      this.viewer.scene.globe.clippingPlanes?.removeAll();
    } else {
      this.pendingClippingPlanes.delete(target);
      const tileset = this.tilesets.get(target);
      tileset?.clippingPlanes?.removeAll();
    }
  }

  private positionOverlay(el: HTMLElement, position: string): void {
    el.style.position = 'absolute';
    el.style.zIndex = '1000';
    if (position.includes('top')) el.style.top = '10px';
    else el.style.bottom = '14px';
    if (position.includes('left')) el.style.left = '10px';
    else el.style.right = '10px';
  }

  private handleAddLayerControl(_args: unknown[], kwargs: Record<string, unknown>): void {
    if (!this.mapContainer) return;
    this.handleRemoveLayerControl([], {});
    const position = normalizeCornerPosition(kwargs.position, 'top-right');
    const collapsed = kwargs.collapsed !== undefined ? Boolean(kwargs.collapsed) : false;

    const lc = new AnymapLayerControl({
      title: 'Layers',
      position,
      collapsed,
      theme: 'dark',
      positioned: true,
      className: 'anymap-cesium-layer-control',
      filterLayers: Array.isArray(kwargs.layers) ? (kwargs.layers as string[]) : undefined,
      onToggle: (id, visible) => {
        this.handleSetVisibility([id, visible], {});
      },
      onOpacityChange: (id, opacity) => {
        this.handleSetOpacity([id, opacity], {});
      },
      onZoomTo: (id) => {
        if (!this.viewer) return;
        const ts = this.tilesets.get(id);
        if (ts) {
          this.viewer.zoomTo(ts);
          return;
        }
        const ds = this.dataSources.get(id);
        if (ds) {
          this.viewer.zoomTo(ds);
          return;
        }
        const ent = this.entities.get(id);
        if (ent) {
          this.viewer.zoomTo(ent);
        }
      },
      onRemove: (id) => {
        if (!this.viewer) return;
        const img = this.imageryLayers.get(id);
        if (img) {
          this.viewer.imageryLayers.remove(img);
          this.imageryLayers.delete(id);
          this.refreshLayerControl();
          return;
        }
        const ts = this.tilesets.get(id);
        if (ts) {
          this.viewer.scene.primitives.remove(ts);
          this.tilesets.delete(id);
          this.refreshLayerControl();
          return;
        }
        const ds = this.dataSources.get(id);
        if (ds) {
          this.viewer.dataSources.remove(ds);
          this.dataSources.delete(id);
          this.refreshLayerControl();
          return;
        }
        const ent = this.entities.get(id);
        if (ent) {
          this.viewer.entities.remove(ent);
          this.entities.delete(id);
          this.refreshLayerControl();
        }
      },
    });

    this.layerControl = lc;
    this.layerControlEl = lc.getElement();
    this.mapContainer.appendChild(this.layerControlEl);
    this.refreshLayerControl();
  }

  private refreshLayerControl(): void {
    if (!this.layerControl) return;
    const entries: LayerControlEntry[] = [];

    this.tilesets.forEach((ts, id) => {
      entries.push({
        id,
        label: id,
        visible: ts.show,
        hasOpacity: false,
        badge: '3D Tiles',
        symbol: '3d',
        color: '#38bdf8',
        group: 'layer',
        zoomable: true,
        removable: true,
      });
    });

    this.dataSources.forEach((ds, id) => {
      entries.push({
        id,
        label: id,
        visible: ds.show,
        hasOpacity: false,
        badge: 'Data',
        symbol: 'vector',
        color: '#60a5fa',
        group: 'layer',
        zoomable: true,
        removable: true,
      });
    });

    this.entities.forEach((ent, id) => {
      entries.push({
        id,
        label: id,
        visible: ent.show,
        hasOpacity: false,
        badge: 'Entity',
        symbol: '3d',
        color: '#a78bfa',
        group: 'layer',
        zoomable: true,
        removable: true,
      });
    });

    this.imageryLayers.forEach((layer, id) => {
      const isBasemap = id.startsWith('basemap-');
      entries.push({
        id,
        label: isBasemap ? id.replace('basemap-', '') : id,
        visible: layer.show,
        opacity: typeof layer.alpha === 'number' ? layer.alpha : 1,
        hasOpacity: true,
        badge: isBasemap ? 'Basemap' : 'Imagery',
        symbol: isBasemap ? 'basemap' : 'raster',
        color: '#38bdf8',
        group: isBasemap ? 'basemap' : 'layer',
        zoomable: false,
        removable: !isBasemap,
      });
    });

    this.layerControl.update(entries);
  }

  private handleRemoveLayerControl(_args: unknown[], _kwargs: Record<string, unknown>): void {
    if (this.layerControl) {
      this.layerControl.destroy();
      this.layerControl = null;
      this.layerControlEl = null;
    } else if (this.layerControlEl) {
      this.layerControlEl.remove();
      this.layerControlEl = null;
    }
  }

  private handleAddLegend(_args: unknown[], kwargs: Record<string, unknown>): void {
    if (!this.mapContainer) return;
    const id = String(kwargs.id || 'legend');
    this.handleRemoveLegend([], { id });
    const items = (kwargs.items as LegendEntry[]) || [];
    const legendEl = buildLegendElement({
      title: kwargs.title as string | undefined,
      items,
    });
    this.positionOverlay(legendEl, String(kwargs.position || 'bottom-right'));
    this.mapContainer.appendChild(legendEl);
    this.legends.set(id, legendEl);
  }

  private handleRemoveLegend(_args: unknown[], kwargs: Record<string, unknown>): void {
    const id = String(kwargs.id || 'legend');
    const el = this.legends.get(id);
    if (el) {
      el.remove();
      this.legends.delete(id);
    }
  }

  // -------------------------------------------------------------------------
  // Cleanup
  // -------------------------------------------------------------------------

  destroy(): void {
    this.destroyed = true;
    this.pendingAsyncOps.clear();
    this.pendingImageryState.clear();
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
    this.handleRemoveLayerControl([], {});
    this.legends.forEach((el) => el.remove());
    this.legends.clear();
    this.entities.clear();
    this.imageryLayers.clear();
    this.tilesets.clear();
    this.dataSources.clear();
  }
}
