/**
 * Potree point cloud viewer type definitions.
 */

export type PointSizeTypeName = 'fixed' | 'attenuated' | 'adaptive';

export type PointShapeName = 'square' | 'circle' | 'paraboloid';

export type PointColorTypeName =
  | 'rgb'
  | 'color'
  | 'depth'
  | 'elevation'
  | 'height'
  | 'intensity'
  | 'intensity_gradient'
  | 'lod'
  | 'level_of_detail'
  | 'point_index'
  | 'classification'
  | 'return_number'
  | 'source'
  | 'normal'
  | 'phong'
  | 'rgb_height'
  | 'composite';

export type GradientName =
  | 'spectral'
  | 'viridis'
  | 'plasma'
  | 'inferno'
  | 'rainbow'
  | 'grayscale'
  | 'yellow_green';

export type CameraViewPreset =
  | 'top'
  | 'bottom'
  | 'front'
  | 'back'
  | 'left'
  | 'right'
  | 'isometric';

export type ClipModeName =
  | 'disabled'
  | 'clip_outside'
  | 'clip_inside'
  | 'highlight_inside';

export type ClipBoxVolumeMode = 'include' | 'exclude';

export interface PotreeViewerConfig {
  pointBudget?: number;
  pointSize?: number;
  fov?: number;
  background?: string;
  edlEnabled?: boolean;
  edlRadius?: number;
  edlStrength?: number;
  showControls?: boolean;
}

export interface PointCloudMaterial {
  size?: number;
  minSize?: number;
  maxSize?: number;
  pointSizeType?: PointSizeTypeName;
  shape?: PointShapeName;
  pointColorType?: PointColorTypeName;
  activeAttributeName?: string;
  color?: string;
  opacity?: number;
  gradient?: GradientName;
  elevationRange?: [number, number];
  intensityRange?: [number, number];
  rgbBrightness?: number;
  rgbContrast?: number;
  rgbGamma?: number;
}

export interface PointCloudConfig {
  url: string;
  name?: string;
  material?: PointCloudMaterial;
  visible?: boolean;
  fitToScreen?: boolean;
}

export interface AnnotationConfig {
  id: string;
  position: [number, number, number];
  title: string;
  description?: string;
  cameraPosition?: [number, number, number];
  cameraTarget?: [number, number, number];
}

export interface ClipBoxConfig {
  id: string;
  center: [number, number, number];
  size: [number, number, number];
  mode?: ClipBoxVolumeMode;
}

export interface CameraConfig {
  position?: [number, number, number];
  target?: [number, number, number];
  up?: [number, number, number];
  fov?: number;
  near?: number;
  far?: number;
}

export interface PotreeStats {
  visiblePoints: number;
  loadedClouds: number;
  totalClouds: number;
}

export interface PickedPointInfo {
  position: [number, number, number];
  pointCloud: string;
}
