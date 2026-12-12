import * as maplibregl from 'maplibre-gl';
import { createStoryMapController, type StoryChapterConfig } from '../../src/core/storyMap';

const map = new maplibregl.Map({
  container: 'map',
  style: 'https://basemaps.cartocdn.com/gl/dark-matter-gl-style/style.json',
  center: [-122.4783, 37.8199],
  zoom: 13.5,
  pitch: 50,
});

const chapters: StoryChapterConfig[] = [
  { id: 'golden-gate', title: 'Golden Gate Bridge', center: [-122.4783, 37.8199], zoom: 13.8, pitch: 55, bearing: 20 },
  { id: 'downtown', title: 'Financial District', center: [-122.399, 37.792], zoom: 14.2, pitch: 52, bearing: -25 },
  { id: 'twin-peaks', title: 'Twin Peaks', center: [-122.4477, 37.7544], zoom: 13.5, pitch: 48, bearing: 40 },
];

const chapterEls = Array.from(document.querySelectorAll<HTMLElement>('.chapter'));

const controller = createStoryMapController({
  chapters,
  chapterElements: chapterEls,
  onChapterChange: (chapter) => {
    map.flyTo({
      center: chapter.center,
      zoom: chapter.zoom,
      pitch: chapter.pitch ?? 0,
      bearing: chapter.bearing ?? 0,
      duration: 1000,
    });
  },
});

document.getElementById('prev-btn')?.addEventListener('click', () => {
  controller.prev();
  chapterEls[controller.getActiveIndex()]?.scrollIntoView({ behavior: 'smooth', block: 'center' });
});
document.getElementById('next-btn')?.addEventListener('click', () => {
  controller.next();
  chapterEls[controller.getActiveIndex()]?.scrollIntoView({ behavior: 'smooth', block: 'center' });
});
