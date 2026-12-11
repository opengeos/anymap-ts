/**
 * Tests for the local-first EPSG resolution used by anymap-ts COG layers.
 */
import { afterEach, describe, expect, it, vi } from 'vitest';
import { localFirstEpsgResolver, localProj4Definition } from '../../src/core/cogLayer';

describe('localProj4Definition', () => {
  it('knows projected codes proj4 does not ship', () => {
    expect(localProj4Definition(5070)).toMatch(/^\+proj=aea /);
    expect(localProj4Definition(32633)).toMatch(/^\+proj=tmerc /);
  });

  it('returns null for codes its tables lack', () => {
    expect(localProj4Definition(999999)).toBeNull();
  });

  it('strips axis swaps', () => {
    expect(localProj4Definition(5070)).not.toMatch(/\+axis=/);
  });
});

describe('localFirstEpsgResolver', () => {
  afterEach(() => vi.unstubAllGlobals());

  it('resolves EPSG:5070 without a network request', async () => {
    const fetchSpy = vi.fn(() => Promise.reject(new Error('offline')));
    vi.stubGlobal('fetch', fetchSpy);
    const projection = await localFirstEpsgResolver(5070);
    expect(fetchSpy).not.toHaveBeenCalled();
    expect((projection as { projName?: string }).projName).toBe('aea');
  });
});
