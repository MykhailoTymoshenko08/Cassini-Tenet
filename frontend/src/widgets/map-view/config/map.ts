/** Vilnius / Šalčininkai border area. */
export const INITIAL_VIEW = {
  longitude: 25.3,
  latitude: 54.75,
  zoom: 7.5,
} as const;

/**
 * How far the map may be panned and zoomed out: [west, south, east, north].
 * The simulation region is 53.5–56.5 N, 23–27.5 E; the limit is the wider region around it
 * (the Baltics, Belarus, north-east Poland) so zooming out still shows new ground, while the
 * map can't drift off to the other side of the world.
 */
export const MAX_BOUNDS: [number, number, number, number] = [12.0, 48.0, 38.0, 62.0];

/** About the whole region above on a laptop screen; further out the country shapes stop helping. */
export const MIN_ZOOM = 4;
