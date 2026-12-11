/**
 * Potree point cloud viewer widget entry point.
 *
 * Uses potree-core (npm) + Three.js for bundled point cloud rendering.
 * No CDN loading required — everything is bundled by esbuild.
 */

import type { AnyModel } from '@anywidget/types';
import {
  Scene,
  PerspectiveCamera,
  WebGLRenderer,
  Color,
  Vector3,
  Box3,
  AmbientLight,
  Euler,
} from 'three';
import { OrbitControls } from 'three/examples/jsm/controls/OrbitControls.js';
import { Potree, PointCloudOctree, PotreeRenderer } from 'potree-core';
import { escapeHtml } from '../utils/html';

interface PotreeModel extends AnyModel {
  get(key: 'width'): string;
  get(key: 'height'): string;
  get(key: 'point_budget'): number;
  get(key: 'point_size'): number;
  get(key: 'fov'): number;
  get(key: 'background'): string;
  get(key: 'edl_enabled'): boolean;
  get(key: 'edl_radius'): number;
  get(key: 'edl_strength'): number;
  get(key: 'point_clouds'): Record<string, {
    url: string;
    name: string;
    visible: boolean;
    material: Record<string, unknown>;
  }>;
  get(key: 'camera_position'): [number, number, number];
  get(key: 'camera_target'): [number, number, number];
  get(key: '_js_calls'): Array<{ id: number; method: string; args: unknown[]; kwargs: Record<string, unknown> }>;
}

/** Where a named point cloud is loaded from and how it should look. */
interface PointCloudSource {
  url: string;
  material?: Record<string, unknown>;
  visible?: boolean;
}

/**
 * Potree point cloud viewer widget using potree-core + Three.js.
 */
class PotreeWidget {
  private model: PotreeModel;
  private el: HTMLElement;
  private container: HTMLDivElement | null = null;
  private canvas: HTMLCanvasElement | null = null;

  private scene: Scene | null = null;
  private camera: PerspectiveCamera | null = null;
  private renderer: WebGLRenderer | null = null;
  private controls: OrbitControls | null = null;
  private potree: Potree | null = null;
  private potreeRenderer: PotreeRenderer | null = null;

  private pointClouds: Map<string, PointCloudOctree> = new Map();
  /** URL and latest config of each named cloud, set when its load starts. */
  private pointCloudSources: Map<string, PointCloudSource> = new Map();
  private pointCloudList: PointCloudOctree[] = [];
  private lastProcessedCallId: number = 0;
  private processedCallIds: Set<number> = new Set();
  private animationId: number = 0;
  private resizeObserver: ResizeObserver | null = null;
  private methodHandlers: Map<string, (args: unknown[], kwargs: Record<string, unknown>) => void> = new Map();
  private readonly onJsCallsChange = (): void => this.processJsCalls();
  private readonly onCustomMessage = (msg: unknown): void => this.handleCustomMessage(msg);

  constructor(model: PotreeModel, el: HTMLElement) {
    this.model = model;
    this.el = el;
    this.registerMethods();
  }

  private registerMethods(): void {
    this.methodHandlers.set('loadPointCloud', (args, kwargs) => this.handleLoadPointCloud(args, kwargs));
    this.methodHandlers.set('removePointCloud', (args, kwargs) => this.handleRemovePointCloud(args, kwargs));
    this.methodHandlers.set('setPointCloudVisibility', (args, kwargs) => this.handleSetPointCloudVisibility(args, kwargs));
    this.methodHandlers.set('setCameraPosition', (args, kwargs) => this.handleSetCameraPosition(args, kwargs));
    this.methodHandlers.set('setCameraTarget', (args, kwargs) => this.handleSetCameraTarget(args, kwargs));
    this.methodHandlers.set('flyTo', (args, kwargs) => this.handleFlyTo(args, kwargs));
    this.methodHandlers.set('fitBounds', (args, kwargs) => this.handleFitBounds(args, kwargs));
    this.methodHandlers.set('flyToPointCloud', (args, kwargs) => this.handleFlyToPointCloud(args, kwargs));
    this.methodHandlers.set('resetCamera', () => this.handleResetCamera());
    this.methodHandlers.set('setPointBudget', (args, kwargs) => this.handleSetPointBudget(args, kwargs));
    this.methodHandlers.set('setPointSize', (args, kwargs) => this.handleSetPointSize(args, kwargs));
    this.methodHandlers.set('setFOV', (args, kwargs) => this.handleSetFOV(args, kwargs));
    this.methodHandlers.set('setBackground', (args, kwargs) => this.handleSetBackground(args, kwargs));
    this.methodHandlers.set('setEDL', (args, kwargs) => this.handleSetEDL(args, kwargs));
  }

  async initialize(): Promise<void> {
    this.el.style.width = '100%';
    this.el.style.display = 'block';

    // Create container
    this.container = document.createElement('div');
    this.container.style.width = this.model.get('width') || '100%';
    this.container.style.height = this.model.get('height') || '600px';
    this.container.style.position = 'relative';
    this.container.style.minWidth = '200px';
    this.el.appendChild(this.container);

    // Create canvas
    this.canvas = document.createElement('canvas');
    this.canvas.style.width = '100%';
    this.canvas.style.height = '100%';
    this.canvas.style.display = 'block';
    this.container.appendChild(this.canvas);

    // Three.js setup
    const fov = this.model.get('fov') || 60;
    const bg = this.model.get('background') || '#000000';

    this.scene = new Scene();
    this.scene.background = new Color(bg);
    this.scene.add(new AmbientLight(0xffffff));

    const rect = this.container.getBoundingClientRect();
    const width = rect.width || 800;
    const height = rect.height || 600;

    this.camera = new PerspectiveCamera(fov, width / height, 0.1, 10000);
    const camPos = this.model.get('camera_position') || [0, 0, 100];
    this.camera.position.set(camPos[0], camPos[1], camPos[2]);

    this.renderer = new WebGLRenderer({
      canvas: this.canvas,
      alpha: true,
      antialias: true,
      precision: 'highp',
      powerPreference: 'high-performance',
    });
    this.renderer.setSize(width, height);
    this.renderer.setPixelRatio(window.devicePixelRatio);

    // OrbitControls for mouse navigation
    this.controls = new OrbitControls(this.camera, this.canvas);
    const camTarget = this.model.get('camera_target') || [0, 0, 0];
    this.controls.target.set(camTarget[0], camTarget[1], camTarget[2]);
    this.controls.update();

    // Potree setup
    this.potree = new Potree();
    this.potree.pointBudget = this.model.get('point_budget') || 1000000;

    const edlEnabled = this.model.get('edl_enabled') !== false;
    const edlRadius = this.model.get('edl_radius') || 1.4;
    const edlStrength = this.model.get('edl_strength') || 0.4;

    this.potreeRenderer = new PotreeRenderer({
      edl: {
        enabled: edlEnabled,
        strength: edlStrength,
        radius: edlRadius,
        opacity: 1.0,
      },
    });

    // Load point clouds from state
    const pointCloudsState = this.model.get('point_clouds') || {};
    for (const [name, config] of Object.entries(pointCloudsState)) {
      await this.loadPointCloud(config.url, name, config.material, config.visible);
    }

    // Listen for model changes and custom comm messages
    this.model.on('change:_js_calls', this.onJsCallsChange);
    this.model.on('msg:custom', this.onCustomMessage);

    // Process pending JS calls from trait and request replay from kernel
    this.processJsCalls();
    if (typeof this.model.send === 'function') {
      try {
        this.model.send({ type: 'request_replay', after_id: this.lastProcessedCallId });
      } catch {
        // Offline / mock model
      }
    }

    // Resize observer
    this.resizeObserver = new ResizeObserver(() => this.onResize());
    this.resizeObserver.observe(this.container);

    // Start animation loop
    this.loop();
  }

  private onResize(): void {
    if (!this.container || !this.renderer || !this.camera) return;
    const rect = this.container.getBoundingClientRect();
    if (rect.width === 0 || rect.height === 0) return;
    this.renderer.setSize(rect.width, rect.height);
    this.camera.aspect = rect.width / rect.height;
    this.camera.updateProjectionMatrix();
  }

  private loop = (): void => {
    this.animationId = requestAnimationFrame(this.loop);
    if (!this.potree || !this.camera || !this.renderer || !this.scene || !this.controls || !this.potreeRenderer) return;

    this.potree.updatePointClouds(this.pointCloudList, this.camera, this.renderer);
    this.controls.update();
    this.potreeRenderer.render({
      renderer: this.renderer,
      scene: this.scene,
      camera: this.camera,
      pointClouds: this.pointCloudList,
    });
  };

  private handleCustomMessage(msg: unknown): void {
    if (!msg || typeof msg !== 'object') return;
    const payload = msg as {
      type?: string;
      call?: { id: number; method: string; args: unknown[]; kwargs: Record<string, unknown> };
      calls?: Array<{ id: number; method: string; args: unknown[]; kwargs: Record<string, unknown> }>;
    };
    if (payload.type === 'js_call' && payload.call) {
      this.dispatchCall(payload.call);
    } else if (payload.type === 'js_calls_replay' && Array.isArray(payload.calls)) {
      for (const call of payload.calls) {
        this.dispatchCall(call);
      }
    }
  }

  private dispatchCall(call: { id: number; method: string; args: unknown[]; kwargs: Record<string, unknown> }): void {
    if (!call || typeof call.id !== 'number') return;
    if (this.processedCallIds.has(call.id)) return;
    this.processedCallIds.add(call.id);
    if (call.id > this.lastProcessedCallId) {
      this.lastProcessedCallId = call.id;
    }
    this.executeMethod(call);
  }

  private processJsCalls(): void {
    const jsCalls = this.model.get('_js_calls') || [];
    for (const call of jsCalls) {
      if (call && call.id > this.lastProcessedCallId && !this.processedCallIds.has(call.id)) {
        this.dispatchCall(call);
      }
    }
  }

  private executeMethod(call: { method: string; args: unknown[]; kwargs: Record<string, unknown> }): void {
    const { method, args, kwargs } = call;
    const handler = this.methodHandlers.get(method);
    if (handler) {
      try {
        handler(args, kwargs);
      } catch (error) {
        console.error(`Error executing method ${method}:`, error);
      }
    } else {
      console.warn(`Unknown Potree method: ${method}`);
    }
  }

  // ---------------------------------------------------------------------------
  // Point Cloud Methods
  // ---------------------------------------------------------------------------

  private async loadPointCloud(
    url: string,
    name: string,
    material?: Record<string, unknown>,
    visible?: boolean
  ): Promise<void> {
    if (!this.potree || !this.scene) return;

    // Point clouds in the `point_clouds` trait are loaded on initialize, and
    // the same clouds then arrive again as replayed `loadPointCloud` calls.
    // A cloud already loaded (or loading) from the same URL is not fetched a
    // second time; only its material and visibility are updated.
    const current = this.pointCloudSources.get(name);
    if (current && current.url === url) {
      current.material = material;
      current.visible = visible;
      const existing = this.pointClouds.get(name);
      if (existing) this.applyPointCloudConfig(existing, material, visible);
      return;
    }

    // Same name, different URL: replace the old cloud cleanly.
    if (current) this.removePointCloud(name);

    const source: PointCloudSource = { url, material, visible };
    this.pointCloudSources.set(name, source);

    try {
      // Split URL into baseUrl + filename for potree-core API
      const lastSlash = url.lastIndexOf('/');
      const baseUrl = url.substring(0, lastSlash + 1);
      const filename = url.substring(lastSlash + 1);

      const pco = await this.potree.loadPointCloud(filename, baseUrl);

      // Removed, replaced, or the viewer was destroyed while loading.
      if (this.pointCloudSources.get(name) !== source || !this.scene) {
        pco.dispose();
        return;
      }

      // Point clouds typically need rotation to align Y-up to Z-up
      pco.rotation.copy(new Euler(-Math.PI / 2, 0, 0));

      // Apply material settings
      pco.material.inputColorEncoding = 1;
      pco.material.outputColorEncoding = 1;
      if (!source.material) {
        pco.material.size = this.model.get('point_size') || 1.0;
        pco.material.shape = 1; // circle
        pco.material.pointSizeType = 2; // adaptive
      }
      // Use the latest config, which may have changed while loading.
      this.applyPointCloudConfig(pco, source.material, source.visible);

      this.scene.add(pco);
      this.pointClouds.set(name, pco);
      this.pointCloudList = Array.from(this.pointClouds.values());

      // Fit camera to show the point cloud
      this.fitToPointClouds();
    } catch (error) {
      if (this.pointCloudSources.get(name) === source) {
        this.pointCloudSources.delete(name);
      }
      console.error('Error loading point cloud:', error);
    }
  }

  /**
   * Apply material options and visibility to a loaded point cloud.
   */
  private applyPointCloudConfig(
    pco: PointCloudOctree,
    material?: Record<string, unknown>,
    visible?: boolean
  ): void {
    if (material) {
      if (material.size !== undefined) pco.material.size = material.size as number;
      if (material.pointSizeType) {
        const types: Record<string, number> = { fixed: 0, attenuated: 1, adaptive: 2 };
        pco.material.pointSizeType = types[material.pointSizeType as string] ?? 2;
      }
      if (material.shape) {
        const shapes: Record<string, number> = { square: 0, circle: 1, paraboloid: 2 };
        pco.material.shape = shapes[material.shape as string] ?? 1;
      }
    }
    pco.visible = visible !== false;
  }

  /**
   * Remove a point cloud (loaded or still loading) by name.
   */
  private removePointCloud(name: string): void {
    this.pointCloudSources.delete(name);
    const pco = this.pointClouds.get(name);
    if (pco) {
      this.scene?.remove(pco);
      pco.dispose();
      this.pointClouds.delete(name);
      this.pointCloudList = Array.from(this.pointClouds.values());
    }
  }

  private fitToPointClouds(): void {
    if (!this.camera || !this.controls || this.pointCloudList.length === 0) return;

    const box = new Box3();
    for (const pco of this.pointCloudList) {
      if (pco.pcoGeometry?.boundingBox) {
        const pcBox = pco.pcoGeometry.boundingBox.clone();
        pcBox.applyMatrix4(pco.matrixWorld);
        box.union(pcBox);
      }
    }

    if (box.isEmpty()) return;

    const center = box.getCenter(new Vector3());
    const size = box.getSize(new Vector3());
    const maxDim = Math.max(size.x, size.y, size.z);

    this.camera.position.copy(center).add(new Vector3(0, -maxDim * 1.5, maxDim * 0.8));
    this.controls.target.copy(center);
    this.controls.update();
  }

  private handleLoadPointCloud(_args: unknown[], kwargs: Record<string, unknown>): void {
    this.loadPointCloud(
      kwargs.url as string,
      kwargs.name as string,
      kwargs.material as Record<string, unknown>,
      kwargs.visible as boolean
    );
  }

  private handleRemovePointCloud(_args: unknown[], kwargs: Record<string, unknown>): void {
    this.removePointCloud(kwargs.name as string);
  }

  private handleSetPointCloudVisibility(_args: unknown[], kwargs: Record<string, unknown>): void {
    const pco = this.pointClouds.get(kwargs.name as string);
    if (pco) {
      pco.visible = kwargs.visible as boolean;
    }
  }

  // ---------------------------------------------------------------------------
  // Camera Methods
  // ---------------------------------------------------------------------------

  private handleSetCameraPosition(_args: unknown[], kwargs: Record<string, unknown>): void {
    if (!this.camera) return;
    this.camera.position.set(
      kwargs.x as number,
      kwargs.y as number,
      kwargs.z as number
    );
  }

  private handleSetCameraTarget(_args: unknown[], kwargs: Record<string, unknown>): void {
    if (!this.controls) return;
    this.controls.target.set(
      kwargs.x as number,
      kwargs.y as number,
      kwargs.z as number
    );
    this.controls.update();
  }

  private handleFlyTo(args: unknown[], kwargs: Record<string, unknown>): void {
    if (!this.camera || !this.controls) return;
    const x = (args[0] as number | undefined) ?? (kwargs.x as number | undefined) ?? 0;
    const y = (args[1] as number | undefined) ?? (kwargs.y as number | undefined) ?? 0;
    const z = (args[2] as number | undefined) ?? (kwargs.z as number | undefined) ?? this.controls.target.z;

    const target = new Vector3(x, y, z);
    const offset = this.camera.position.clone().sub(this.controls.target);
    if (offset.lengthSq() === 0) {
      offset.set(0, -50, 30);
    }
    if (typeof kwargs.zoom === 'number' && kwargs.zoom > 0) {
      const distance = Math.max(1, 1000 / Math.pow(2, kwargs.zoom));
      offset.setLength(distance);
    }
    this.controls.target.copy(target);
    this.camera.position.copy(target).add(offset);
    this.controls.update();
  }

  private handleFitBounds(args: unknown[], _kwargs: Record<string, unknown>): void {
    if (!this.camera || !this.controls) return;
    const bounds = args[0] as number[] | undefined;
    if (!Array.isArray(bounds) || bounds.length < 4) {
      this.fitToPointClouds();
      return;
    }
    let min: Vector3;
    let max: Vector3;
    if (bounds.length >= 6) {
      min = new Vector3(bounds[0], bounds[1], bounds[2]);
      max = new Vector3(bounds[3], bounds[4], bounds[5]);
    } else {
      min = new Vector3(bounds[0], bounds[1], 0);
      max = new Vector3(bounds[2], bounds[3], 0);
    }
    const box = new Box3(min, max);
    const center = box.getCenter(new Vector3());
    const size = box.getSize(new Vector3());
    const maxDim = Math.max(size.x, size.y, size.z, 1);
    this.camera.position.copy(center).add(new Vector3(0, -maxDim * 1.5, maxDim * 0.8));
    this.controls.target.copy(center);
    this.controls.update();
  }

  private handleFlyToPointCloud(_args: unknown[], kwargs: Record<string, unknown>): void {
    const name = kwargs.name as string;
    if (name) {
      const pco = this.pointClouds.get(name);
      if (pco && this.camera && this.controls && pco.pcoGeometry?.boundingBox) {
        const box = pco.pcoGeometry.boundingBox.clone();
        box.applyMatrix4(pco.matrixWorld);
        const center = box.getCenter(new Vector3());
        const size = box.getSize(new Vector3());
        const maxDim = Math.max(size.x, size.y, size.z);
        this.camera.position.copy(center).add(new Vector3(0, -maxDim * 1.5, maxDim * 0.8));
        this.controls.target.copy(center);
        this.controls.update();
      }
    } else {
      this.fitToPointClouds();
    }
  }

  private handleResetCamera(): void {
    this.fitToPointClouds();
  }

  // ---------------------------------------------------------------------------
  // Visualization Settings
  // ---------------------------------------------------------------------------

  private handleSetPointBudget(_args: unknown[], kwargs: Record<string, unknown>): void {
    if (!this.potree) return;
    this.potree.pointBudget = kwargs.budget as number;
  }

  private handleSetPointSize(_args: unknown[], kwargs: Record<string, unknown>): void {
    const size = kwargs.size as number;
    this.pointClouds.forEach(pco => {
      pco.material.size = size;
    });
  }

  private handleSetFOV(_args: unknown[], kwargs: Record<string, unknown>): void {
    if (!this.camera) return;
    this.camera.fov = kwargs.fov as number;
    this.camera.updateProjectionMatrix();
  }

  private handleSetBackground(_args: unknown[], kwargs: Record<string, unknown>): void {
    if (!this.scene) return;
    this.scene.background = new Color(kwargs.color as string);
  }

  private handleSetEDL(_args: unknown[], kwargs: Record<string, unknown>): void {
    if (!this.potreeRenderer) return;
    this.potreeRenderer.setEDL({
      enabled: kwargs.enabled as boolean,
      radius: kwargs.radius as number,
      strength: kwargs.strength as number,
      opacity: 1.0,
    });
  }

  // ---------------------------------------------------------------------------
  // Cleanup
  // ---------------------------------------------------------------------------

  destroy(): void {
    this.model.off('change:_js_calls', this.onJsCallsChange);
    this.model.off('msg:custom', this.onCustomMessage);
    cancelAnimationFrame(this.animationId);

    if (this.resizeObserver) {
      this.resizeObserver.disconnect();
      this.resizeObserver = null;
    }

    this.pointClouds.forEach(pco => pco.dispose());
    this.pointClouds.clear();
    this.pointCloudSources.clear();
    this.pointCloudList = [];

    this.potreeRenderer?.dispose();
    this.potreeRenderer = null;

    this.controls?.dispose();
    this.controls = null;

    this.renderer?.dispose();
    this.renderer = null;

    this.scene = null;
    this.camera = null;
    this.potree = null;

    if (this.container && this.container.parentNode) {
      this.container.parentNode.removeChild(this.container);
    }
    this.container = null;
    this.canvas = null;
  }
}

/**
 * anywidget render function.
 */
async function render({ model, el }: { model: PotreeModel; el: HTMLElement }): Promise<() => void> {
  const widget = new PotreeWidget(model as PotreeModel, el);

  try {
    await widget.initialize();
  } catch (error) {
    console.error('Failed to initialize Potree viewer:', error);
    el.innerHTML = `
      <div style="display:flex;align-items:center;justify-content:center;height:400px;
        background:linear-gradient(135deg,#0f0f23,#1a1a3e);color:#e57373;font-family:sans-serif;
        border-radius:8px;padding:24px;">
        <div style="text-align:center">
          <div style="font-size:20px;margin-bottom:12px;">Failed to initialize Potree viewer</div>
          <div style="font-size:12px;color:#666;margin-top:12px;">${escapeHtml(error)}</div>
        </div>
      </div>
    `;
  }

  return () => {
    widget.destroy();
  };
}

export default { render };
