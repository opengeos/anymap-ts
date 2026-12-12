/**
 * Reusable TypeScript StoryMap scrollytelling controller.
 *
 * Observes narrative chapter elements via IntersectionObserver (plus manual
 * jump/next/prev controls) and synchronizes map camera & layer state.
 */

export interface StoryChapterConfig {
  id: string;
  title: string;
  description?: string;
  center: [number, number];
  zoom: number;
  bearing?: number;
  pitch?: number;
  layers?: Record<string, boolean>;
  layerOpacity?: Record<string, number>;
}

export interface StoryMapControllerOptions {
  chapters: StoryChapterConfig[];
  chapterElements: HTMLElement[];
  onChapterChange: (chapter: StoryChapterConfig, index: number) => void;
  threshold?: number;
}

export interface StoryMapControllerHandle {
  getActiveIndex: () => number;
  activateChapter: (index: number) => void;
  next: () => void;
  prev: () => void;
  destroy: () => void;
}

export interface StoryMapTarget {
  flyTo?: (options: {
    center: [number, number];
    zoom?: number;
    bearing?: number;
    pitch?: number;
    duration?: number;
  }) => unknown;
  setVisibility?: (layerId: string, visible: boolean) => unknown;
  setOpacity?: (layerId: string, opacity: number) => unknown;
  setLayoutProperty?: (layerId: string, name: string, value: unknown) => unknown;
  getLayer?: (layerId: string) => unknown;
}

/**
 * Apply a StoryChapter's camera pose, layer visibility, and layer opacity onto a
 * MapLibre/Mapbox map or renderer target.
 */
export function applyStoryChapter(
  target: StoryMapTarget,
  chapter: StoryChapterConfig,
  duration = 900,
): void {
  if (typeof target.flyTo === 'function') {
    target.flyTo({
      center: chapter.center,
      zoom: chapter.zoom,
      bearing: chapter.bearing ?? 0,
      pitch: chapter.pitch ?? 0,
      duration,
    });
  }
  if (chapter.layers) {
    for (const [layerId, visible] of Object.entries(chapter.layers)) {
      if (typeof target.setVisibility === 'function') {
        target.setVisibility(layerId, Boolean(visible));
      } else if (
        typeof target.setLayoutProperty === 'function' &&
        (!target.getLayer || target.getLayer(layerId))
      ) {
        target.setLayoutProperty(layerId, 'visibility', visible ? 'visible' : 'none');
      }
    }
  }
  if (chapter.layerOpacity && typeof target.setOpacity === 'function') {
    for (const [layerId, opacity] of Object.entries(chapter.layerOpacity)) {
      target.setOpacity(layerId, Number(opacity));
    }
  }
}

export function createStoryMapController(
  options: StoryMapControllerOptions,
): StoryMapControllerHandle {
  const { chapters, chapterElements, onChapterChange } = options;
  let activeIndex = -1;
  let observer: IntersectionObserver | null = null;

  const activateChapter = (index: number): void => {
    if (index < 0 || index >= chapters.length || index === activeIndex) return;
    activeIndex = index;
    chapterElements.forEach((el, i) => {
      el.classList.toggle('active', i === index);
      el.setAttribute('aria-current', i === index ? 'step' : 'false');
    });
    onChapterChange(chapters[index], index);
  };

  if (typeof IntersectionObserver !== 'undefined' && chapterElements.length > 0) {
    observer = new IntersectionObserver(
      (entries) => {
        for (const entry of entries) {
          if (entry.isIntersecting) {
            const idx = chapterElements.indexOf(entry.target as HTMLElement);
            if (idx >= 0) activateChapter(idx);
          }
        }
      },
      { threshold: options.threshold ?? 0.45 },
    );
    for (const el of chapterElements) {
      observer.observe(el);
    }
  }

  if (chapters.length > 0) {
    activateChapter(0);
  }

  return {
    getActiveIndex: () => activeIndex,
    activateChapter,
    next: () => activateChapter(Math.min(chapters.length - 1, activeIndex + 1)),
    prev: () => activateChapter(Math.max(0, activeIndex - 1)),
    destroy: () => {
      observer?.disconnect();
      observer = null;
    },
  };
}
