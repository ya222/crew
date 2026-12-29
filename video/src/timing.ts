import { Easing, interpolate } from "remotion";
import storyboard from "../storyboard.json";

export const COLORS = storyboard.meta.colors;
export const SCENES = storyboard.scenes;
export const BOARD = { width: 1600, height: 900 };
export const LINES = ["#1c63e6", "#c93388", "#8a4a1e", "#e5b800", "#0b8a4b", "#2fa9df", "#e5b800", "#c93388", "#ee7203", "#2fa9df", "#1c63e6", "#6a35b1"];

export const SNAP = Easing.bezier(0.16, 1, 0.3, 1);
export const WHIP = Easing.bezier(0.7, 0, 0.2, 1);
export const DRIFT = Easing.bezier(0.4, 0, 0.6, 1);
export const ramp = (t: number, from: number, to: number, a = 0, b = 1, easing = SNAP) =>
  interpolate(t, [from, to], [a, b], { easing, extrapolateLeft: "clamp", extrapolateRight: "clamp" });
// A value that hits at a moment and dies away.
export const hit = (t: number, at: number, fall = 0.6) => (t < at ? 0 : Math.exp((-(t - at) / fall) * 4));

// Between the claim that expires at 17.5 s and the takeover at 20 s, one second is cut, which is two beats of silence. All
// other times here and in the storyboard are from before that cut. This turns a second of the film into one of those, and
// speeds up and slows down gently in between.
export const CUT = 1;
export const story = (film: number) => {
  if (film <= 17.5) return film;
  if (film >= 19) return film + CUT;
  const part = (film - 17.5) / 1.5;
  return 17.5 + 1.5 * part + CUT * (3 - 2 * part) * part * part;
};

// Which moment of the project a board shows, in seconds, at each second of the film.
const MOMENTS: Record<string, [number, number][]> = {
  transit: [[0, 200], [4, 200], [6, 740], [8, 1500], [10, 2350], [11, 2782], [12.6, 2900]],
  classic: [[11.4, 3300], [13, 3579], [16.6, 3760]],
  lineage: [[15.4, 5480], [17.5, 5691], [20, 5804], [22.6, 5960]],
  tower: [[21.4, 5990], [23, 6094], [26.6, 6094]],
  layers: [[25.4, 6200], [30, 9000], [32, 10819], [34.6, 11000]],
  headquarters: [[33.4, 11380], [35.8, 11760], [38, 12300], [40, 13240], [41, 13700], [41.5, 14480], [42, 15124], [52, 15169]],
};
export const momentOf = (design: string, t: number) => {
  const keys = MOMENTS[design];
  return interpolate(t, keys.map(k => k[0]), keys.map(k => k[1]), { extrapolateLeft: "clamp", extrapolateRight: "clamp" });
};

export type Look = { design: string; look: string; label: string; from: number; to: number };
export const LOOKS: Look[] = SCENES.flatMap(scene =>
  (scene.looks ?? []).map((look, i) => ({
    design: scene.id, look, label: scene.label!, from: scene.lookFrom?.[i] ?? scene.startSec + i * (scene.lookSec ?? 2), to: scene.startSec + (i + 1) * (scene.lookSec ?? 2),
  })),
);
// Where each board stands in the city, by its middle.
const TILE = { x: 1660, y: 960 };
export const STATIONS: Record<string, [number, number]> = {
  transit: [0, 0], classic: [2500, 0], lineage: [4700, 1500], tower: [7200, 1500], layers: [9400, 0], headquarters: [16500, 0],
};
// The wall is around Headquarters, which is its last tile.
export const tile = (i: number): [number, number] => [STATIONS.headquarters[0] - (3 - (i % 4)) * TILE.x, STATIONS.headquarters[1] - (3 - Math.floor(i / 4)) * TILE.y];
const WALL: [number, number] = [STATIONS.headquarters[0] - 1.5 * TILE.x, STATIONS.headquarters[1] - 1.5 * TILE.y];

// The camera. Each key puts one point of a board (in its own pixels) in the middle of the picture.
type Key = { t: number; at: [number, number]; focus?: [number, number]; zoom: number; tilt?: [number, number]; ease?: (n: number) => number };
const WIDE_KEYS: Key[] = [
  { t: 0, at: STATIONS.transit, zoom: 0.9, tilt: [0, 0] },
  { t: 4, at: STATIONS.transit, zoom: 0.96, tilt: [0, 0], ease: DRIFT },
  { t: 5.2, at: STATIONS.transit, zoom: 0.9, tilt: [3, -7], ease: WHIP },
  { t: 7.7, at: STATIONS.transit, zoom: 0.95, tilt: [1, 3], ease: DRIFT },
  { t: 8.4, at: STATIONS.transit, focus: [600, 260], zoom: 1.62, tilt: [2, 6], ease: WHIP },
  { t: 9.8, at: STATIONS.transit, focus: [660, 260], zoom: 1.7, tilt: [1, 3], ease: DRIFT },
  { t: 10.6, at: STATIONS.transit, focus: [800, 440], zoom: 2.3, tilt: [0, -3], ease: WHIP },
  { t: 11.7, at: STATIONS.transit, focus: [810, 445], zoom: 2.4, tilt: [0, 0], ease: DRIFT },
  { t: 12.3, at: STATIONS.classic, zoom: 0.92, tilt: [2, 6], ease: WHIP },
  { t: 12.75, at: STATIONS.classic, zoom: 0.94, tilt: [1, 4], ease: DRIFT },
  { t: 13.15, at: STATIONS.classic, focus: [500, 185], zoom: 1.9, tilt: [0, 0], ease: WHIP },
  { t: 14.4, at: STATIONS.classic, focus: [510, 190], zoom: 1.96, tilt: [0, -2], ease: DRIFT },
  { t: 15.1, at: STATIONS.classic, zoom: 0.95, tilt: [2, -6], ease: WHIP },
  { t: 15.7, at: STATIONS.classic, zoom: 0.97, tilt: [2, -4], ease: DRIFT },
  { t: 16.35, at: STATIONS.lineage, zoom: 0.92, tilt: [2, 5], ease: WHIP },
  { t: 16.7, at: STATIONS.lineage, zoom: 0.94, tilt: [2, 4], ease: DRIFT },
  { t: 17.4, at: STATIONS.lineage, focus: [640, 545], zoom: 1.85, tilt: [0, 2], ease: WHIP },
  { t: 20.6, at: STATIONS.lineage, focus: [690, 540], zoom: 2, tilt: [0, -2], ease: DRIFT },
  { t: 21.2, at: STATIONS.lineage, zoom: 0.95, tilt: [2, -5], ease: WHIP },
  { t: 21.7, at: STATIONS.lineage, zoom: 0.97, tilt: [2, -4], ease: DRIFT },
  { t: 22.35, at: STATIONS.tower, zoom: 0.92, tilt: [2, 5], ease: WHIP },
  { t: 22.75, at: STATIONS.tower, zoom: 0.94, tilt: [2, 4], ease: DRIFT },
  { t: 23.1, at: STATIONS.tower, focus: [500, 195], zoom: 1.95, tilt: [0, 0], ease: WHIP },
  { t: 25.6, at: STATIONS.tower, focus: [500, 195], zoom: 1.95, tilt: [0, 0] },
  { t: 26.25, at: STATIONS.layers, zoom: 0.9, tilt: [2, 6], ease: WHIP },
  { t: 28, at: STATIONS.layers, focus: [660, 340], zoom: 1.15, tilt: [2, 3], ease: DRIFT },
  { t: 31.8, at: STATIONS.layers, focus: [620, 290], zoom: 1.55, tilt: [1, -3], ease: DRIFT },
  { t: 32.3, at: STATIONS.layers, focus: [680, 400], zoom: 1.12, tilt: [0, 0], ease: SNAP },
  { t: 33.7, at: STATIONS.layers, focus: [690, 390], zoom: 1.18, tilt: [1, -3], ease: DRIFT },
  { t: 34.35, at: STATIONS.headquarters, focus: [430, 330], zoom: 2, tilt: [0, 5], ease: WHIP },
  { t: 37.7, at: STATIONS.headquarters, focus: [440, 540], zoom: 2, tilt: [0, 3], ease: DRIFT },
  { t: 38.4, at: STATIONS.headquarters, focus: [1090, 230], zoom: 1.7, tilt: [0, -3], ease: WHIP },
  { t: 41.7, at: STATIONS.headquarters, focus: [1080, 240], zoom: 1.86, tilt: [0, 2], ease: DRIFT },
  { t: 42.35, at: STATIONS.headquarters, focus: [1090, 230], zoom: 1.7, tilt: [0, 0], ease: SNAP },
  { t: 43.4, at: STATIONS.headquarters, focus: [1085, 235], zoom: 1.78, tilt: [0, -1], ease: DRIFT },
  { t: 45, at: WALL, zoom: 0.218, tilt: [4, -5], ease: WHIP },
  { t: 48, at: WALL, zoom: 0.224, tilt: [1, 4], ease: DRIFT },
  { t: 52, at: WALL, zoom: 0.262, tilt: [0, 0], ease: DRIFT },
];
// The same for a phone, whose picture is 1080 wide and 1350 high. A whole board is small there, so the camera is mostly close,
// and what matters fills the width.
const PHONE_KEYS: Key[] = [
  { t: 0, at: STATIONS.transit, zoom: 0.95 },
  { t: 4, at: STATIONS.transit, zoom: 1, ease: DRIFT },
  { t: 4.6, at: STATIONS.transit, focus: [745, 450], zoom: 0.57, ease: WHIP },
  { t: 6, at: STATIONS.transit, focus: [745, 450], zoom: 0.58, tilt: [1, -3], ease: DRIFT },
  { t: 7.7, at: STATIONS.transit, zoom: 0.66, tilt: [1, 3], ease: DRIFT },
  { t: 8.4, at: STATIONS.transit, focus: [690, 330], zoom: 1.42, tilt: [1, 4], ease: WHIP },
  { t: 9.8, at: STATIONS.transit, focus: [720, 330], zoom: 1.5, tilt: [1, 2], ease: DRIFT },
  { t: 10.6, at: STATIONS.transit, focus: [780, 450], zoom: 2, tilt: [0, -3], ease: WHIP },
  { t: 11.7, at: STATIONS.transit, focus: [785, 455], zoom: 2.08, ease: DRIFT },
  { t: 12.3, at: STATIONS.classic, zoom: 0.65, tilt: [2, 6], ease: WHIP },
  { t: 12.75, at: STATIONS.classic, zoom: 0.67, tilt: [1, 4], ease: DRIFT },
  { t: 13.15, at: STATIONS.classic, focus: [332, 270], zoom: 1.58, ease: WHIP },
  { t: 14.4, at: STATIONS.classic, focus: [332, 272], zoom: 1.61, tilt: [0, -1], ease: DRIFT },
  { t: 15.1, at: STATIONS.classic, zoom: 0.66, tilt: [2, -6], ease: WHIP },
  { t: 15.7, at: STATIONS.classic, zoom: 0.68, tilt: [2, -4], ease: DRIFT },
  { t: 16.35, at: STATIONS.lineage, zoom: 0.65, tilt: [2, 5], ease: WHIP },
  { t: 16.7, at: STATIONS.lineage, zoom: 0.67, tilt: [2, 4], ease: DRIFT },
  { t: 17.4, at: STATIONS.lineage, focus: [630, 530], zoom: 1.36, tilt: [0, 1], ease: WHIP },
  { t: 20.6, at: STATIONS.lineage, focus: [640, 530], zoom: 1.42, tilt: [0, -1], ease: DRIFT },
  { t: 21.2, at: STATIONS.lineage, zoom: 0.66, tilt: [2, -5], ease: WHIP },
  { t: 21.7, at: STATIONS.lineage, zoom: 0.68, tilt: [2, -4], ease: DRIFT },
  { t: 22.35, at: STATIONS.tower, zoom: 0.65, tilt: [2, 5], ease: WHIP },
  { t: 22.75, at: STATIONS.tower, zoom: 0.67, tilt: [2, 4], ease: DRIFT },
  { t: 23.1, at: STATIONS.tower, focus: [290, 235], zoom: 1.8, ease: WHIP },
  { t: 25.6, at: STATIONS.tower, focus: [290, 235], zoom: 1.8 },
  { t: 26.25, at: STATIONS.layers, zoom: 0.65, tilt: [2, 6], ease: WHIP },
  { t: 28, at: STATIONS.layers, focus: [625, 400], zoom: 0.8, tilt: [1, 3], ease: DRIFT },
  { t: 31.8, at: STATIONS.layers, focus: [606, 380], zoom: 0.9, tilt: [1, -2], ease: DRIFT },
  { t: 32.3, at: STATIONS.layers, focus: [612, 400], zoom: 0.83, ease: SNAP },
  { t: 33.7, at: STATIONS.layers, focus: [608, 395], zoom: 0.87, tilt: [1, -2], ease: DRIFT },
  { t: 34.35, at: STATIONS.headquarters, focus: [302, 340], zoom: 1.76, tilt: [0, 4], ease: WHIP },
  { t: 37.7, at: STATIONS.headquarters, focus: [302, 540], zoom: 1.76, tilt: [0, 2], ease: DRIFT },
  { t: 38.4, at: STATIONS.headquarters, focus: [1090, 400], zoom: 1.02, tilt: [0, -3], ease: WHIP },
  { t: 41.7, at: STATIONS.headquarters, focus: [1084, 385], zoom: 1.04, tilt: [0, 2], ease: DRIFT },
  { t: 42.35, at: STATIONS.headquarters, focus: [1090, 400], zoom: 1.02, ease: SNAP },
  { t: 43.4, at: STATIONS.headquarters, focus: [1086, 395], zoom: 1.04, tilt: [0, -1], ease: DRIFT },
  { t: 45, at: WALL, zoom: 0.152, tilt: [4, -5], ease: WHIP },
  { t: 48, at: WALL, zoom: 0.157, tilt: [1, 4], ease: DRIFT },
  { t: 52, at: WALL, zoom: 0.2, ease: DRIFT },
];
const place = ({ at, focus = [800, 450], zoom, tilt = [0, 0] }: Key) => ({ x: at[0] + focus[0] - 800, y: at[1] + focus[1] - 450, zoom, rx: tilt[0], ry: tilt[1] });
export const camera = (t: number, phone: boolean) => {
  const KEYS = phone ? PHONE_KEYS : WIDE_KEYS;
  const next = Math.max(1, KEYS.findIndex(key => key.t > t)), at = t >= KEYS.at(-1)!.t ? KEYS.length - 1 : next;
  const from = place(KEYS[at - 1]), to = place(KEYS[at]), part = ramp(t, KEYS[at - 1].t, KEYS[at].t, 0, 1, KEYS[at].ease ?? DRIFT);
  const mix = (a: number, b: number) => a + (b - a) * part;
  const zoom = Math.exp(mix(Math.log(from.zoom), Math.log(to.zoom)));
  // Steers so that a zoom goes straight to its target, although the zoom itself is not even.
  const far = Math.abs(to.zoom - from.zoom) < 1e-6 ? part : (1 / zoom - 1 / from.zoom) / (1 / to.zoom - 1 / from.zoom);
  const same = Math.hypot(to.x - from.x, to.y - from.y) < 7000 && KEYS[at].at === KEYS[at - 1].at, along = same || KEYS[at].at === WALL ? far : part;
  return { x: from.x + (to.x - from.x) * along, y: from.y + (to.y - from.y) * along, zoom, rx: mix(from.rx, to.rx), ry: mix(from.ry, to.ry) };
};
// Time for everything that drifts by itself. It stands still while the crew is stopped.
export const drifting = (t: number) => (t < 23.05 ? t : t < 26 ? 23.05 : t - 2.95);
