import { loadFont as loadMono } from "@remotion/google-fonts/JetBrainsMono";
import { loadFont } from "@remotion/google-fonts/Overpass";
import type { CSSProperties, ReactNode } from "react";
import { AbsoluteFill, Html5Audio, Img, spring, staticFile, useCurrentFrame, useVideoConfig } from "remotion";
import { Board } from "./Board";
import { BOARD, COLORS, LINES, LOOKS, type Look, SCENES, STATIONS, SNAP, WHIP, camera, drifting, hit, momentOf, ramp, story, tile } from "./timing";

const DISPLAY = loadFont("normal", { weights: ["800"], subsets: ["latin"] }).fontFamily;
const MONO = loadMono("normal", { weights: ["400"], subsets: ["latin"] }).fontFamily;
const WORDMARK = '"Nimbus Mono PS", Courier, "Courier New", monospace'; // As on the homepage.
const GOAL = "You are the lead. The goal is version 2.0: invoices, search that forgives typos, and an import for catalogs of 200,000 products, all with tests.";
const WIPE = 0.36;
// The film has two shapes: wide, and tall for a phone. The middle of the camera is a little above that of the picture, over
// the captions.
const useShape = () => {
  const { width, height } = useVideoConfig(), phone = width < height;
  return { width, height, phone, middle: { x: width / 2, y: phone ? 500 : 450 } };
};

const Glow = ({ x, y, size, color, opacity }: { x: number; y: number; size: number; color: string; opacity: number }) => (
  <div style={{ position: "absolute", left: x - size / 2, top: y - size / 2, width: size, height: size, opacity, background: `radial-gradient(closest-side, ${color}, transparent)` }} />
);

// Behind everything: a metro map, printed charcoal on charcoal. It moves slower than the boards, so it seems far below them.
const ROUTES: { points: [number, number][]; count: number; shade: string }[] = [
  { points: [[-400, 1180], [700, 1180], [1500, 380], [2500, 380], [2900, 780], [4600, 780]], count: 5, shade: "#1a1a1d" },
  { points: [[300, -300], [300, 420], [1000, 1120], [1000, 1900]], count: 3, shade: "#161618" },
  { points: [[-400, 250], [900, 250], [1700, 1050], [2700, 1050], [3300, 450], [4600, 450]], count: 4, shade: "#17171a" },
  { points: [[2050, -300], [2050, 500], [3100, 1550], [3100, 1900]], count: 4, shade: "#19191c" },
];
const PITCH = 44;
// The same route, `by` to its side, with its corners where the shifted stretches meet.
const beside = (points: [number, number][], by: number) => points.map(([x, y], i) => {
  const way = (a: [number, number], b: [number, number]) => { const n = Math.hypot(b[0] - a[0], b[1] - a[1]); return [(b[0] - a[0]) / n, (b[1] - a[1]) / n]; };
  const before = way(points[Math.max(0, i - 1)], points[Math.max(1, i)]), after = way(points[Math.min(points.length - 2, i)], points[Math.min(points.length - 1, i + 1)]);
  const sum = [-(before[1] + after[1]), before[0] + after[0]], size = Math.hypot(sum[0], sum[1]), miter = by / ((sum[0] / size) * -after[1] + (sum[1] / size) * after[0]);
  return `${x + (sum[0] / size) * miter} ${y + (sum[1] / size) * miter}`;
}).join("L");
const Backdrop = ({ t }: { t: number }) => {
  const { width, height, phone } = useShape(), { x, y, zoom } = camera(t, phone), slow = drifting(t), wall = ramp(t, 43.5, 45.2, 0, 1, WHIP);
  const left = Math.min(x, 9400 + (x - 9400) * 0.12) * 0.13 + slow * 5, top = y * 0.1;
  return (
    <AbsoluteFill style={{ background: COLORS.background }}>
      <svg width={width} height={height} style={{ position: "absolute" }}>
        <g transform={`translate(${width / 2} ${height / 2}) scale(${(phone ? 1.3 : 1.05) + (zoom - 0.9) * 0.05 - wall * 0.08}) translate(${-960 - left} ${-600 - top})`} fill="none" strokeLinejoin="round">
          {ROUTES.map(({ points, count, shade }, r) => (
            <g key={r}>
              {Array.from({ length: count }, (_, i) => <path key={i} d={`M${beside(points, (i - (count - 1) / 2) * PITCH)}`} stroke={shade} strokeWidth={PITCH - 9} />)}
            </g>
          ))}
        </g>
      </svg>
      <AbsoluteFill style={{ background: "radial-gradient(70% 60% at 50% 0%, #ffffff0f, transparent)" }} />
    </AbsoluteFill>
  );
};

// The line that joins the stations, and the train that the camera follows along it.
const STOPS = Object.values(STATIONS);
const TRACK = [[-6000, 0], STOPS[0], [2500, 0], [3200, 0], [4700, 1500], [7200, 1500], [7900, 1500], [9400, 0], [16500, 0], [30000, 0]];
const Track = ({ t }: { t: number }) => {
  const path = `M${TRACK.map(p => p.join(" ")).join("L")}`, on = ramp(t, 5.7, 6.1) * (1 - ramp(t, 43.6, 44.6));
  return (
    <svg style={{ position: "absolute", overflow: "visible", opacity: on }} width={1} height={1}>
      <path d={path} fill="none" stroke={COLORS.primary} strokeWidth={20} strokeLinejoin="round" />
      {STOPS.slice(0, -1).flatMap(([sx, sy], i) => [-880, 880].map(side => (
        <circle key={`${i}${side}`} cx={sx + side} cy={sy} r={26} fill={COLORS.background} stroke={COLORS.primary} strokeWidth={14} />
      )))}
    </svg>
  );
};

const Frame = ({ children, color, lit, glow = 1 }: { children: ReactNode; color: string; lit: number; glow?: number }) => (
  <div style={{ position: "absolute", left: -BOARD.width / 2, top: -BOARD.height / 2, ...BOARD, borderRadius: 14, overflow: "hidden", background: COLORS.surface,
    boxShadow: `0 0 0 3px ${color}${lit > 0.5 ? "" : "33"}, 0 0 ${50 * glow}px ${color}${Math.round(Math.min(1, lit * 0.18 * glow) * 255).toString(16).padStart(2, "0")}, 0 50px 110px #000b` }}>
    {children}
  </div>
);

// A board at its station. A new look rides in behind a bar of light.
const Station = ({ design, t }: { design: string; t: number }) => {
  const scene = SCENES.find(s => s.id === design)!, looks = LOOKS.filter(l => l.design === design), [x, y] = STATIONS[design];
  const opening = design === "transit", fade = opening ? 0.1 * ramp(t, 0, 0.8) * (1 - ramp(t, 4, 4.4)) + ramp(t, 5.1, 5.7) : 1;
  const blur = opening ? 9 * (1 - ramp(t, 5.1, 5.45)) : 0;
  return (
    <div style={{ position: "absolute", left: x, top: y }}>
      <div style={{ opacity: fade, filter: blur > 0.05 ? `blur(${blur}px)` : undefined }}>
      <Frame color={scene.color!} lit={1}>
        {looks.map((look, i) => {
          const start = look.from - WIPE / 2, part = i === 0 ? 1 : ramp(t, start, start + WIPE, 0, 1, n => n), next = looks[i + 1];
          if (part <= 0 || (next && t > next.from + WIPE / 2)) return null;
          return (
            <div key={look.look} style={{ position: "absolute", inset: 0, clipPath: part < 1 ? `inset(0 ${(1 - part) * 100}% 0 0)` : undefined }}>
              <Board design={design} look={look.look} seconds={drifting(t)} moment={momentOf(design, t)} />
            </div>
          );
        })}
        {looks.slice(1).map(({ look, from }) => {
          const part = ramp(t, from - WIPE / 2, from + WIPE / 2, 0, 1, n => n);
          return part > 0 && part < 1 ? <div key={look} style={{ position: "absolute", top: 0, bottom: 0, left: `${part * 100}%`, width: 420, marginLeft: -400,
            background: `linear-gradient(90deg, transparent, ${scene.color}66 60%, #fff 95%, transparent)`, mixBlendMode: "screen" }} /> : null;
        })}
        {MARKS.filter(mark => mark.design === design).map(({ at, until, box: [left, top, right, bottom], color }) => {
          const on = ramp(t, at, at + 0.35) * (1 - ramp(t, until, until + 0.3)), grow = (1 - ramp(t, at, at + 0.35)) * 26;
          return on > 0 ? <div key={at} style={{ position: "absolute", left: left - grow, top: top - grow, width: right - left + grow * 2, height: bottom - top + grow * 2, borderRadius: 6, opacity: on,
            boxShadow: `0 0 0 2.5px ${color}, 0 0 ${26 + 10 * Math.sin(t * 9)}px 4px ${color}` }} /> : null;
        })}
      </Frame>
      </div>
      {opening && <Opening t={t} />}
    </div>
  );
};

// What to look at, in a board's own pixels: the failed check, the expired claim, the stop.
const MARKS: { design: string; at: number; until: number; box: [number, number, number, number]; color: string }[] = [
  { design: "classic", at: 13.1, until: 14.5, box: [14, 45, 640, 68], color: "#ff5a1f" },
  { design: "tower", at: 23.1, until: 24.5, box: [6, 47, 549, 75], color: "#ff3b30" },
  { design: "lineage", at: 17.55, until: 19.3, box: [256, 586, 1000, 610], color: "#ff3b30" },
];

// The prompt becomes the first station: its box shrinks to the left of the map. From there twelve lines leave one by one,
// one for each note, and each runs along the row of its agent. All of this is in the pixels of the board, from its middle.
const JOINS = SCENES.find(scene => scene.id === "crew")!.joins!;
const HOME = { left: -968, top: -262, width: 122, height: 122 }, OPEN = { left: -730, top: -170, width: 1460, height: 366 }, OPEN_PHONE = { left: -488, top: -290, width: 976, height: 510 };
const Opening = ({ t }: { t: number }) => {
  const open = useShape().phone ? OPEN_PHONE : OPEN;
  if (t > 6.2) return null;
  const come = ramp(t, 0, 0.5), shrink = ramp(t, 4, 4.4, 0, 1, WHIP), gone = 1 - ramp(t, 5.75, 6.15), typed = Math.max(0, Math.min(GOAL.length, Math.floor((t - 0.35) * 44)));
  const at = (key: keyof typeof HOME) => open[key] + (HOME[key] - open[key]) * shrink, words = 1 - ramp(t, 4, 4.16), kick = JOINS.reduce((sum, when) => Math.max(sum, hit(t, when, 0.35)), 0);
  const typing = typed < GOAL.length && t > 0.35, blink = typing || Math.floor(t * 4) % 2 === 0 || t > 4, door = HOME.left + HOME.width;
  return (
    <div style={{ position: "absolute", left: 0, top: 0, opacity: gone }}>
      <svg style={{ position: "absolute", overflow: "visible" }} width={1} height={1}>
        {JOINS.map((when, i) => {
          if (t < when) return null;
          const from = HOME.top + HOME.height / 2 + (i - 5.5) * 9, y = 113 + i * 24.7 - 450, turn = Math.abs(y - from), start = door + 14 + (6 - Math.abs(i - 5.5)) * 5, end = 24;
          const long = start - door + 20 + turn * Math.SQRT2 + (end - start - turn), part = ramp(t, when, when + 0.62, 0, 1, SNAP), run = part * long, first = start - door + 20;
          const head = run < first ? [door - 20 + run, from] : run < first + turn * Math.SQRT2 ? [start + (run - first) / Math.SQRT2, from + (Math.sign(y - from) * (run - first)) / Math.SQRT2] : [start + turn + run - first - turn * Math.SQRT2, y];
          return (
            <g key={i}>
              <path d={`M${door - 20} ${from}H${start}L${start + turn} ${y}H${end}`} fill="none" stroke={LINES[i]} strokeWidth={8} strokeLinejoin="round" strokeDasharray={`${run} 9999`} />
              <circle cx={head[0]} cy={head[1]} r={9} fill="#fff" stroke={LINES[i]} strokeWidth={5} />
            </g>
          );
        })}
      </svg>
      <div style={{ position: "absolute", left: at("left"), top: at("top"), width: at("width"), height: at("height"), boxSizing: "border-box", overflow: "hidden", borderRadius: 20 + 10 * shrink, background: COLORS.surface,
        border: `${4 + 5 * shrink}px solid ${shrink > 0.5 ? COLORS.primary : COLORS.accent}`, boxShadow: "0 40px 90px #000a", scale: `${(0.96 + 0.04 * come) * (1 + kick * 0.07)}`, opacity: 0.35 + 0.65 * come, color: COLORS.primary, font: `400 49px/1.42 ${MONO}` }}>
        <div style={{ position: "absolute", left: 54, top: 44, width: open.width - 110, opacity: words }}>
          <span style={{ opacity: 0 }}>&gt; </span>{GOAL.slice(0, typed)}
          <span style={{ display: "inline-block", width: 26, height: 52, verticalAlign: "-11px", marginLeft: 4, background: COLORS.accent, opacity: blink ? 1 : 0.15 }} />
        </div>
        {/* The sign of the prompt stays in sight, all the way into the station. */}
        <div style={{ position: "absolute", left: 54 + (31 - 54) * shrink, top: 44 + (6 - 44) * shrink, fontSize: 49 + 21 * shrink, color: COLORS.accent }}>&gt;</div>
      </div>
    </div>
  );
};

// Sixteen live boards at once are too much to draw for every frame. So 15 of them are filmed first, each by itself, at a
// rate that is plenty for their size, and the wall shows those pictures.
export const TILE_FPS = 15, WALL_FROM = 43.5;
export const Filmed = ({ i }: { i: number }) => {
  const t = useCurrentFrame() / TILE_FPS, { design, look } = LOOKS[i];
  const from = { transit: 6500, classic: 7200, lineage: 7900, tower: 8600, layers: 6900, headquarters: 9500 }[design]!;
  return <Board design={design} look={look} seconds={t} moment={from + t * 260} />;
};

const Tile = ({ look, i, t }: { look: Look; i: number; t: number }) => {
  const [x, y] = tile(i), last = i === 15, at = 44 + (i < 8 ? i / 4 : 1 + i / 8), on = last ? 1 : ramp(t, at, at + 0.3), color = SCENES.find(s => s.id === look.design)!.color!;
  const beat = hit(t, at, 0.5) + hit(t, 47, 0.6), picture = Math.floor((t - WALL_FROM) * TILE_FPS + 1e-6);
  return (
    <div style={{ position: "absolute", left: x, top: y, scale: `${1 + beat * 0.035}`, zIndex: beat > 0.05 ? 2 : 1 }}>
      <Frame color={color} lit={on} glow={1 + beat * 4}>
        <div style={{ opacity: 0.05 + 0.95 * on, filter: beat > 0.02 ? `brightness(${1 + beat * 0.7})` : undefined }}>
          {last ? <Board design={look.design} look={look.look} seconds={drifting(t)} moment={momentOf(look.design, t)} />
            : <Img src={staticFile(`tiles/${i}/${String(picture).padStart(3, "0")}.jpeg`)} style={{ ...BOARD, display: "block" }} />}
        </div>
      </Frame>
    </div>
  );
};

const World = ({ t }: { t: number }) => {
  const { phone, middle } = useShape(), cam = camera(t, phone), before = camera(t - 1 / 120, phone), after = camera(t + 1 / 120, phone);
  // Half a frame of movement, as a shutter would see it.
  const speed = [(after.x - before.x) * cam.zoom, (after.y - before.y) * cam.zoom].map(n => Math.min(60, Math.abs(n) * 0.28)), blurred = Math.max(...speed) > 1.5;
  const wall = t >= WALL_FROM, seen = SCENES.filter(s => s.looks && t >= (s.id === "transit" ? 0 : s.startSec - 0.4) && t < s.startSec + s.durationSec + 0.4);
  const jolt = [[13, 13], [23.02, 16], [32, 10], [42, 9]].reduce((sum, [at, size]) => sum + hit(t, at, 0.45) * size * Math.sin((t - at) * 70), 0);
  const dim = ramp(t, 48, 48.8);
  return (
    <AbsoluteFill style={{ filter: [blurred && "url(#shutter)", dim > 0 && `brightness(${1 - dim * 0.86}) saturate(${1 - dim * 0.3}) blur(${dim * 5}px)`].filter(Boolean).join(" ") || undefined }}>
      <svg width={0} height={0} style={{ position: "absolute" }}><filter id="shutter" x="0" y="0" width="1" height="1"><feGaussianBlur stdDeviation={speed.join(" ")} edgeMode="duplicate" /></filter></svg>
      <AbsoluteFill style={{ perspective: 2400, perspectiveOrigin: "50% 42%" }}>
        <div style={{ position: "absolute", left: middle.x, top: middle.y, width: 0, height: 0, transformStyle: "flat",
          transform: `translate(${jolt}px, ${jolt * 0.4}px) rotateX(${cam.rx}deg) rotateY(${cam.ry}deg) scale(${cam.zoom}) translate(${-cam.x}px, ${-cam.y}px)` }}>
          <Track t={t} />
          {wall ? LOOKS.map((look, i) => <Tile key={i} look={look} i={i} t={t} />) : seen.map(s => <Station key={s.id} design={s.id} t={t} />)}
        </div>
      </AbsoluteFill>
    </AbsoluteFill>
  );
};

// Rings and flashes on the big moments.
const Hits = ({ t }: { t: number }) => {
  const { phone } = useShape();
  const rings: [number, number, number, string][] = phone ? [[11, 625, 390, "#ffffff"], [13.05, 520, 185, "#ff5a36"], [17.5, 540, 590, "#ff3b30"], [20, 540, 580, "#4d8dff"], [23.05, 520, 190, "#ff3b30"], [32, 540, 420, "#ffffff"], [42, 540, 420, "#4be3a0"], [47, 540, 500, "#ffffff"]]
    : [[11, 965, 420, "#ffffff"], [13.05, 560, 215, "#ff5a36"], [17.5, 700, 540, "#ff3b30"], [20, 700, 530, "#4d8dff"], [23.05, 420, 205, "#ff3b30"], [32, 960, 380, "#ffffff"], [42, 960, 420, "#4be3a0"], [47, 960, 450, "#ffffff"]];
  return (
    <AbsoluteFill style={{ mixBlendMode: "screen" }}>
      {rings.map(([at, x, y, color]) => {
        const part = ramp(t, at, at + 0.9);
        if (part <= 0 || part >= 1) return null;
        const size = 80 + part * 1500;
        return <div key={at}>
          <Glow x={x} y={y} size={1500} color={color} opacity={(1 - part) * 0.2} />
          <div style={{ position: "absolute", left: x - size / 2, top: y - size / 2, width: size, height: size, borderRadius: "50%", border: `${10 * (1 - part) + 1}px solid ${color}`, opacity: (1 - part) * 0.9 }} />
        </div>;
      })}
    </AbsoluteFill>
  );
};

const rise = (t: number, at: number, out: number, by = 34): CSSProperties => {
  const come = ramp(t, at, at + 0.4), go = ramp(t, out - 0.22, out, 0, 1, n => n * n);
  return { opacity: come * (1 - go), translate: `0 ${(1 - come) * by - go * 16}px`, filter: `blur(${(1 - come) * 9 + go * 7}px)` };
};

const Words = ({ t }: { t: number }) => {
  const { phone } = useShape();
  return (
  <>
    <AbsoluteFill style={{ background: phone ? "linear-gradient(transparent 58%, #0c0c0ed9 74%, #0c0c0efa 88%)" : "linear-gradient(transparent 66%, #0c0c0ecc 81%, #0c0c0ef5 100%)", opacity: 1 - ramp(t, 44, 44.6) }} />
    {SCENES.map(scene => {
      const end = scene.startSec + scene.durationSec;
      if (t < scene.startSec || t >= end) return null;
      const look = LOOKS.findLast(l => l.design === scene.id && l.from <= t), name = look && { light: "Light", dark: "Dark", bone: "Bone", black: "Subway black", watch: "Watch", negative: "Negative", dial: "Yellow dial", blue: "Blue signs", sheets: "White sheets" }[look.look];
      return (
        <div key={scene.id} style={{ position: "absolute", left: phone ? 68 : 110, right: phone ? 40 : 90, ...(phone ? { top: 1035 } : { bottom: 74 }), color: COLORS.primary, fontFamily: DISPLAY, fontWeight: 800 }}>
          {look && <div style={{ ...rise(t, scene.startSec + 0.1, end), display: "flex", alignItems: "center", gap: 16, fontSize: phone ? 42 : 34, marginBottom: phone ? 20 : 14 }}>
            <span style={{ width: 22, height: 22, borderRadius: 22, border: `7px solid ${scene.color}`, background: "#fff" }} />
            <span>{look.label}</span>
            <span key={look.look} style={{ color: "#b8b5ad", ...rise(t, look.from, 99, 18) }}>{name}</span>
          </div>}
          <div style={{ display: "flex", flexDirection: phone ? "column" : "row", gap: phone ? 0 : "0.28em", fontSize: phone ? 80 : 72, lineHeight: 1.1, letterSpacing: "-0.015em", whiteSpace: "nowrap", textShadow: "0 4px 30px #000" }}>
            {scene.caption.map((part, i) => <span key={part} style={rise(t, scene.beats[i], end)}>{part}</span>)}
          </div>
        </div>
      );
    })}
  </>
  );
};

const Close = ({ t }: { t: number }) => {
  const { fps } = useVideoConfig(), { width, height, phone } = useShape();
  if (t < 48) return null;
  const pop = spring({ frame: (t - 48) * fps, fps, config: { damping: 15, stiffness: 130, mass: 0.8 } }), line = ramp(t, 48.25, 49.3);
  return (
    <AbsoluteFill>
      <div style={{ position: "absolute", left: 0, right: 0, top: phone ? 250 : 205, textAlign: "center", font: `400 ${phone ? 430 : 380}px/1 ${WORDMARK}`, letterSpacing: "-0.08em", color: "#6aa0ff", WebkitTextStroke: "5px #6aa0ff",
        opacity: ramp(t, 48, 48.2), scale: `${0.8 + 0.2 * pop}`, filter: `blur(${14 * (1 - ramp(t, 48, 48.4))}px)` }}>crew</div>
      <svg width={width} height={height} style={{ position: "absolute" }}>
        <path d={`M-40 ${phone ? 750 : 625}H${-40 + line * (phone ? 1000 : 1550)}`} stroke={COLORS.primary} strokeWidth={12} />
        <circle cx={phone ? 960 : 1510} cy={phone ? 750 : 625} r={19 * ramp(t, 49.05, 49.5)} fill={COLORS.background} stroke={COLORS.primary} strokeWidth={11} opacity={ramp(t, 49.05, 49.2)} />
      </svg>
      <div style={{ position: "absolute", left: 0, right: 0, top: phone ? 850 : 690, padding: phone ? "0 60px" : 0, textAlign: "center", fontFamily: DISPLAY, fontWeight: 800, fontSize: phone ? 78 : 66, lineHeight: 1.15, textWrap: "balance", letterSpacing: "-0.015em", color: COLORS.primary, ...rise(t, 48.7, 99) }}>Full swarm orchestration in one lightweight tool.</div>
      <div style={{ position: "absolute", left: 0, right: 0, top: phone ? 1090 : 810, textAlign: "center", font: `400 ${phone ? 54 : 48}px/1.2 ${MONO}`, color: "#b8b5ad", ...rise(t, 49.1, 99) }}>github.com/ya222/crew</div>
    </AbsoluteFill>
  );
};

export const Film = () => {
  const frame = useCurrentFrame(), { fps } = useVideoConfig(), t = story(frame / fps);
  return (
    <AbsoluteFill style={{ background: COLORS.background, overflow: "hidden" }}>
      <Backdrop t={t} />
      <World t={t} />
      <Hits t={t} />
      <AbsoluteFill style={{ background: "radial-gradient(75% 75% at 50% 45%, transparent 62%, #0009 100%)", opacity: t >= 23.05 && t < 26 ? 1 : 0.6 }} />
      <Words t={t} />
      <Close t={t} />
      <Html5Audio src={staticFile("score.wav")} />
    </AbsoluteFill>
  );
};
