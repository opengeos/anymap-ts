import {
  PotreeViewerWidget,
  formatPointCount,
  type PotreeModel,
} from '../../src/potree/index';
import type {
  GradientName,
  PointColorTypeName,
  PointShapeName,
} from '../../src/types/potree';

interface SampleDataset {
  id: string;
  label: string;
  url: string;
  pointSize: number;
}

const DATASETS: Record<string, SampleDataset> = {
  lion: {
    id: 'lion',
    label: 'Lion Takanawa',
    url: 'https://potree.github.io/potree/pointclouds/lion_takanawa/cloud.js',
    pointSize: 1.0,
  },
  sorvilier: {
    id: 'sorvilier',
    label: 'Sorvilier LiDAR Terrain',
    url: 'https://potree.github.io/potree/pointclouds/vol_total/cloud.js',
    pointSize: 1.0,
  },
  pump: {
    id: 'pump',
    label: 'Industrial Pump (Potree 2.0)',
    url: 'https://raw.githubusercontent.com/tentone/potree-core/master/example/data/pump/metadata.json',
    pointSize: 1.2,
  },
};

function createStandaloneModel(initial: Record<string, unknown>): PotreeModel {
  const store = new Map<string, unknown>(Object.entries(initial));
  const listeners = new Map<string, Array<(...args: unknown[]) => void>>();

  return {
    get(key: string) {
      return store.get(key);
    },
    set(key: string, value: unknown) {
      store.set(key, value);
      for (const cb of listeners.get(`change:${key}`) ?? []) {
        cb();
      }
    },
    save_changes() {},
    send() {},
    on(event: string, cb: (...args: unknown[]) => void) {
      if (!listeners.has(event)) listeners.set(event, []);
      listeners.get(event)!.push(cb);
    },
    off(event: string, cb?: (...args: unknown[]) => void) {
      if (!cb) {
        listeners.delete(event);
      } else {
        const list = listeners.get(event);
        if (list) listeners.set(event, list.filter((fn) => fn !== cb));
      }
    },
  } as unknown as PotreeModel;
}

const viewerEl = document.getElementById('viewer') as HTMLElement;

const state = {
  pointBudget: 1_000_000,
  pointSize: 1.0,
  edlEnabled: true,
  edlRadius: 1.4,
  edlStrength: 0.4,
  background: '#1a1a2e',
  pointShape: 'circle' as PointShapeName,
  colorMode: 'rgb' as PointColorTypeName,
  gradient: 'spectral' as GradientName,
  activeDataset: 'lion',
};

const model = createStandaloneModel({
  width: '100%',
  height: '100%',
  point_budget: state.pointBudget,
  point_size: state.pointSize,
  fov: 60,
  background: state.background,
  edl_enabled: state.edlEnabled,
  edl_radius: state.edlRadius,
  edl_strength: state.edlStrength,
  show_controls: false,
  point_clouds: {},
  annotations: {},
  clip_boxes: [],
  clip_mode: 'disabled',
  camera_position: [0, 0, 100],
  camera_target: [0, 0, 0],
  _js_calls: [],
});

const widget = new PotreeViewerWidget(model, viewerEl);

async function loadDataset(key: string): Promise<void> {
  const ds = DATASETS[key] ?? DATASETS.lion;
  if (state.activeDataset && state.activeDataset !== ds.id) {
    widget.removePointCloud(state.activeDataset);
  }
  state.activeDataset = ds.id;

  const infoDataset = document.getElementById('infoDataset');
  if (infoDataset) infoDataset.textContent = ds.label;

  const infoVisible = document.getElementById('infoVisible');
  if (infoVisible) infoVisible.textContent = 'Loading...';

  await widget.loadPointCloud(
    ds.url,
    ds.id,
    {
      size: state.pointSize,
      pointSizeType: 'adaptive',
      shape: state.pointShape,
      pointColorType: state.colorMode,
      gradient: state.gradient,
    },
    true,
    true
  );
}

async function init(): Promise<void> {
  await widget.initialize();
  await loadDataset('lion');

  window.setInterval(() => {
    const infoVisible = document.getElementById('infoVisible');
    if (infoVisible) {
      const stats = widget.getStats();
      infoVisible.textContent =
        stats.visiblePoints > 0 ? formatPointCount(stats.visiblePoints) : 'Streaming...';
    }
  }, 400);
}

// Wire controls
document.getElementById('datasetSelect')?.addEventListener('change', (e) => {
  const select = e.target as HTMLSelectElement;
  void loadDataset(select.value);
});

document.getElementById('colorMode')?.addEventListener('change', (e) => {
  const val = (e.target as HTMLSelectElement).value as PointColorTypeName;
  state.colorMode = val;
  const gradGroup = document.getElementById('gradientGroup');
  if (gradGroup) {
    gradGroup.style.display = val === 'elevation' ? 'block' : 'none';
  }
  widget.setPointColorType(val);
});

document.getElementById('gradient')?.addEventListener('change', (e) => {
  const val = (e.target as HTMLSelectElement).value as GradientName;
  state.gradient = val;
  widget.setGradient(val);
});

document.getElementById('pointBudget')?.addEventListener('input', (e) => {
  const val = parseInt((e.target as HTMLInputElement).value, 10);
  state.pointBudget = val;
  const budgetValue = document.getElementById('budgetValue');
  const infoBudget = document.getElementById('infoBudget');
  if (budgetValue) budgetValue.textContent = formatPointCount(val);
  if (infoBudget) infoBudget.textContent = val.toLocaleString();
  widget.setPointBudget(val);
});

document.getElementById('pointSize')?.addEventListener('input', (e) => {
  const val = parseFloat((e.target as HTMLInputElement).value);
  state.pointSize = val;
  const sizeValue = document.getElementById('sizeValue');
  const infoSize = document.getElementById('infoSize');
  if (sizeValue) sizeValue.textContent = val.toFixed(1);
  if (infoSize) infoSize.textContent = val.toFixed(1);
  widget.setPointSize(val);
});

document.getElementById('pointShape')?.addEventListener('change', (e) => {
  const val = (e.target as HTMLSelectElement).value as PointShapeName;
  state.pointShape = val;
  widget.setPointShape(val);
});

document.getElementById('btn-edl')?.addEventListener('click', (e) => {
  state.edlEnabled = !state.edlEnabled;
  (e.target as HTMLButtonElement).textContent = `EDL: ${state.edlEnabled ? 'On' : 'Off'}`;
  const infoEDL = document.getElementById('infoEDL');
  if (infoEDL) infoEDL.textContent = state.edlEnabled ? 'Yes' : 'No';
  widget.setEDL(state.edlEnabled, state.edlRadius, state.edlStrength);
});

document.getElementById('btn-iso')?.addEventListener('click', () => widget.setCameraView('isometric'));
document.getElementById('btn-top')?.addEventListener('click', () => widget.setCameraView('top'));
document.getElementById('btn-front')?.addEventListener('click', () => widget.setCameraView('front'));
document.getElementById('btn-reset')?.addEventListener('click', () => widget.resetCamera());

void init();
