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
