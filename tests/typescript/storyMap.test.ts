import { describe, it, expect } from 'vitest';
import { createStoryMapController, type StoryChapterConfig } from '../../src/core/storyMap';

describe('StoryMap scrollytelling controller', () => {
  it('activates initial chapter, supports next/prev/jump navigation, and updates active classes', () => {
    const chapters: StoryChapterConfig[] = [
      { id: 'c1', title: 'One', center: [-122.4, 37.8], zoom: 12 },
      { id: 'c2', title: 'Two', center: [-74.0, 40.7], zoom: 11 },
      { id: 'c3', title: 'Three', center: [2.35, 48.85], zoom: 13 },
    ];
    const elements = chapters.map(() => document.createElement('section'));
    const visited: string[] = [];

    const ctrl = createStoryMapController({
      chapters,
      chapterElements: elements,
      onChapterChange: (ch) => visited.push(ch.id),
    });

    expect(ctrl.getActiveIndex()).toBe(0);
    expect(elements[0].classList.contains('active')).toBe(true);
    expect(visited).toEqual(['c1']);

    ctrl.next();
    expect(ctrl.getActiveIndex()).toBe(1);
    expect(elements[1].classList.contains('active')).toBe(true);
    expect(elements[0].classList.contains('active')).toBe(false);

    ctrl.activateChapter(2);
    expect(ctrl.getActiveIndex()).toBe(2);
    ctrl.next(); // clamped at end
    expect(ctrl.getActiveIndex()).toBe(2);

    ctrl.prev();
    expect(ctrl.getActiveIndex()).toBe(1);
    expect(visited).toEqual(['c1', 'c2', 'c3', 'c2']);

    ctrl.destroy();
  });
});
