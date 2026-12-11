/**
 * Leaflet setup module — imports Leaflet and exposes it globally so that
 * traditional Leaflet plugins (leaflet.heat, etc.) can attach to L.
 *
 * This module MUST be imported before any plugin side-effect imports.
 */

// Plain 'leaflet' so plugins that import it (leaflet.heat) share this copy.
import * as L from 'leaflet';

(globalThis as any).L = L;

export { L };
