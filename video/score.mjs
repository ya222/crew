// Writes the soundtrack, public/score.wav. Every sound in it is a recording from boards/sounds, at 120 beats a minute:
// moved in pitch by playing it faster or slower, sometimes backwards, with some echo of the room around it.
import { execFileSync } from "node:child_process";
import { readFileSync, readdirSync, writeFileSync } from "node:fs";
const RATE = 48000, LENGTH = 51, left = new Float64Array(RATE * LENGTH), right = new Float64Array(RATE * LENGTH), room = new Float64Array(RATE * LENGTH);
const SOUNDS = {};
for (const design of readdirSync("site/sounds"))
  for (const file of readdirSync(`site/sounds/${design}`)) {
    const raw = execFileSync("ffmpeg", ["-v", "error", "-i", `site/sounds/${design}/${file}`, "-f", "f32le", "-ac", "1", "-ar", RATE, "-"], { maxBuffer: 1e8 });
    SOUNDS[`${design}.${file.slice(0, -4)}`] = new Float32Array(raw.buffer.slice(raw.byteOffset, raw.byteOffset + raw.length));
  }
// The note that each sound plays by itself, from docs/sounds.md, as a MIDI number.
const NOTE = { "transit.claimed": 71, "transit.ready": 83, "transit.joined": 62, "classic.claimed": 71, "classic.ready": 85, "classic.joined": 69, "lineage.claimed": 65, "lineage.ready": 79, "lineage.joined": 60,
  "layers.claimed": 62, "layers.ready": 74, "tower.claimed": 69, "tower.ready": 83, "tower.joined": 67, "headquarters.claimed": 67, "headquarters.ready": 71 };

// Every sound with a pitch stands in the same small room, and the beat stands in none.
const ROOM = 0.13, beat = [], news = [];
function play(name, at, { move = 0, gain = 1, pan = 0, wet = ROOM, back = false, cut = 0 } = {}) {
  const sound = SOUNDS[name];
  if (!sound) throw new Error(`there is no sound ${name}`);
  // Two beats of silence are cut out before the takeover, which is at 20 s here and at 19 s in the film. See src/timing.ts.
  if (at >= 20) at -= 1;
  const speed = 2 ** (move / 12), length = Math.floor(sound.length / speed), start = Math.round(at * RATE), a = Math.cos(((pan + 1) * Math.PI) / 4) * Math.SQRT2, b = Math.sin(((pan + 1) * Math.PI) / 4) * Math.SQRT2;
  const stop = cut ? Math.min(length, Math.floor(cut * RATE)) : length;
  for (let i = 0; i < stop && start + i < left.length; i++) {
    if (start + i < 0) continue;
    const from = (back ? length - 1 - i : i) * speed, whole = Math.floor(from), part = from - whole;
    const value = ((sound[whole] ?? 0) * (1 - part) + (sound[whole + 1] ?? 0) * part) * gain * Math.min(1, (stop - i) / 400);
    left[start + i] += value * a;
    right[start + i] += value * b;
    room[start + i] += value * wet;
  }
}
const note = (name, midi, at, options = {}) => play(name, at, { ...options, move: midi - NOTE[name] });
// The beat waits until the end, because it makes way for the notifications: it starts far behind them, and dips under each.
const thump = (at, gain = 1) => beat.push([at, dip => play("layers.joined", at, { move: -4, gain: 0.85 * gain * dip, wet: 0 })]);
const tick = (at, gain = 1, pan = 0.15) => beat.push([at, dip => play("tower.claimed", at, { move: 12, gain: 0.4 * gain * dip, pan, wet: 0, cut: 0.05 })]);
// So does the tune that runs along underneath.
const tune = [], soft = (name, midi, at, options) => tune.push([at, dip => note(name, midi, at, { ...options, gain: options.gain * dip })]);
const event = (name, at, options = {}) => { news.push(at); play(name, at, options); };

// Two seconds of music in the voice of one design. `chord` is three notes, and `drive` from 1 to 3 is how busy it is.
function bar(design, start, chord, drive, { voice = "claimed", low = `${design}.claimed`, gain = 1, until = 2, lift = 0 } = {}) {
  const [a, b, c] = chord, run = [a, c, b + 12, c, a + 12, c, b + 12, c + 12];
  const step = drive === 1 ? 0.5 : drive === 2 ? 0.25 : 0.125;
  for (let i = 0; i * step < until - 0.001; i++) {
    const at = start + i * step, strong = Number.isInteger(i * step * 2);
    soft(`${design}.${voice}`, run[(drive === 3 ? i : drive === 2 ? i : i * 2) % 8] + lift, at, { gain: (strong ? 0.95 : 0.7) * gain, pan: (i % 4 - 1.5) * 0.18 });
    if (drive > 1 && !strong) tick(at, 0.8);
  }
  for (const at of [0, 0.5, 1, 1.5]) if (at < until) thump(start + at, drive === 1 ? 0.7 : 1);
  for (const [at, midi] of [[0, a - 12], [0.75, a - 12], [1, a - 12], [1.75, c - 12]]) if (at < until) soft(low, midi, start + at, { gain: 0.6 * gain });
  if (drive > 1) for (const [at, midi] of [[0.75, c + 12], [1.5, b + 12]]) if (at < until) soft(`${design}.ready`, midi + lift, start + at, { gain: 0.62 * gain, pan: 0.5 });
}

// 0 to 4 s: the goal is typed. This is the one sound that is not from the boards: a recording of someone typing fast, from
// assets/typing.ogg, for as long as the letters appear.
const raw = execFileSync("ffmpeg", ["-v", "error", "-ss", "10.93", "-t", "3.32", "-i", "assets/typing.ogg", "-af", "afade=t=in:d=0.005,afade=t=out:st=3.24:d=0.08", "-f", "f32le", "-ac", "1", "-ar", RATE, "-"], { maxBuffer: 1e8 });
SOUNDS.typing = new Float32Array(raw.buffer.slice(raw.byteOffset, raw.byteOffset + raw.length));
play("typing", 0.34, { gain: 0.8, wet: 0 });
for (const at of [0.5, 1.5, 2.5]) note("transit.joined", 50, at, { gain: 0.35 });
// 4 to 6 s: twelve agents join, faster and faster.
thump(4, 1.3); note("transit.joined", 50, 4, { gain: 0.8 });
const JOINS = JSON.parse(readFileSync("storyboard.json")).scenes.find(scene => scene.id === "crew").joins;
const RISE = [62, 66, 69, 74, 76, 78, 81, 83, 86, 88, 90, 93];
for (const [i, midi] of RISE.entries()) { note(i % 2 ? "transit.claimed" : "transit.joined", midi, JOINS[i], { gain: 0.9, pan: (i % 2 ? 1 : -1) * 0.3 }); }
news.push(...JOINS);
thump(5.5, 0.8);
// Transit, in D. The first landing is at 11 s.
bar("transit", 6, [62, 66, 69], 2);
bar("transit", 8, [59, 62, 66], 2);
bar("transit", 10, [55, 59, 62], 2, { until: 0.75 });
// The build to the landing: from 9 s, notes between those of the tune, climbing and louder each time. From 10 s the drum
// comes twice as often. All of it stops at 10.75 s, which leaves the landing a quarter of a second of room.
for (const [i, midi] of [62, 66, 71, 74, 71, 74, 79].entries()) soft("transit.claimed", midi, 9.125 + i * 0.25, { gain: 0.14 + 0.86 * (i / 6) ** 1.4, pan: i % 2 ? 0.2 : -0.2 });
thump(10.25, 0.9); thump(10.625, 0.7);
event("transit.finished", 11, { gain: 1.2 }); thump(11, 1.4); note("transit.joined", 50, 11, { gain: 0.8 }); note("transit.joined", 57, 11.5, { gain: 0.5 });
// Classic, in A. The check fails at 13 s.
bar("classic", 12, [57, 61, 64], 2, { until: 1 });
event("classic.failed", 13, { gain: 1.35 }); thump(13, 1.5);
bar("classic", 14, [54, 57, 61], 2);
// Lineage, from A minor to C. The claim expires at 17.5 s, and someone takes over at 20 s.
bar("lineage", 16, [57, 60, 64], 2, { until: 1.5 });
event("lineage.expired", 17.5, { gain: 1.3 });
// Its three notes are 0.2 s apart. Stretched to 0.25 s, at the same pitch, each falls on the beat of the film.
const slow = execFileSync("ffmpeg", ["-v", "error", "-i", "site/sounds/lineage/resumed.mp3", "-af", "rubberband=tempo=0.8:transients=crisp:detector=percussive", "-f", "f32le", "-ac", "1", "-ar", RATE, "-"], { maxBuffer: 1e8 });
SOUNDS["lineage.takeover"] = new Float32Array(slow.buffer.slice(slow.byteOffset, slow.byteOffset + slow.length));
event("lineage.takeover", 20, { gain: 0.95 });
// The takeover is heard alone. The music comes back under its end, and rises until the next board.
bar("lineage", 21, [53, 57, 60], 2, { gain: 0.75, until: 1 });
// Control tower, in G. The stop is at 23 s. From 24.6 to 26 s there is nothing at all.
bar("tower", 22, [55, 59, 62], 2, { until: 1 });
// The build to the stop starts as the music comes back at 21 s, and goes from the harp of Lineage to the tones of Control
// tower: notes between those of the tune, climbing and louder each time. From 22 s the drum comes twice as often.
for (const [i, midi] of [60, 65, 69, 72, 71, 74, 79, 83].entries()) soft(i < 4 ? "lineage.claimed" : "tower.claimed", midi, 21.125 + i * 0.25, { gain: 0.25 + 0.75 * (i / 7) ** 1.3, pan: i % 2 ? 0.2 : -0.2 });
thump(22.25, 0.8); thump(22.75, 0.9);
event("tower.stopped", 23, { gain: 1.5, wet: 0 }); thump(23, 1.6);
// Layers, in G. It comes back quietly, and the release opens at 32 s.
bar("layers", 26, [55, 59, 62], 1); bar("layers", 28, [52, 55, 59], 2); bar("layers", 30, [48, 52, 55], 3, { gain: 1.05 });
for (let i = 0; i < 8; i++) thump(31 + i * 0.125, 0.4 + i * 0.09);
event("layers.finished", 32, { gain: 1.3 }); thump(32, 1.6);
for (const [i, midi] of [74, 79, 83, 86, 91].entries()) note("layers.ready", midi, 32 + i * 0.125, { gain: 0.7, pan: (i - 2) * 0.35 });
bar("layers", 32, [50, 54, 57], 3, { gain: 0.95 });
// Headquarters, in G. The last landing is at 42 s.
// Four bars, whose chords come home to G with the
// landing. The last two build up to it: from 38 s, notes between those of the tune, climbing and louder each time, and from
// 40 s the drum twice as often. The beat goes on until the fanfare takes over from it at 41.625 s.
bar("headquarters", 34, [55, 59, 62], 2, { gain: 0.8 }); bar("headquarters", 36, [52, 55, 59], 2, { gain: 0.8 });
bar("headquarters", 38, [48, 52, 55], 2, { gain: 0.8 }); bar("headquarters", 40, [50, 54, 57], 2, { gain: 0.85, until: 1.6 });
for (const [i, midi] of [60, 64, 67, 72, 67, 72, 76, 79, 74, 78, 81, 78, 81, 86].entries()) soft("headquarters.claimed", midi, 38.125 + i * 0.25, { gain: 0.12 + 0.73 * (i / 13) ** 1.4, pan: i % 2 ? 0.2 : -0.2 });
for (const [i, at] of [40.25, 40.75, 41.25].entries()) thump(at, 0.7 + i * 0.15);
// The fanfare has three quick notes that lead in to its first long one, 0.346 s after its start. Its own time is a little
// off that of the film, so both parts are stretched by a few percent, at the same pitch: the quick ones are the three
// steps before the beat, the first long one is on the beat, and the last on the next.
const stretched = tempo => { const raw = execFileSync("ffmpeg", ["-v", "error", "-i", "site/sounds/headquarters/allDone.mp3", "-af", `rubberband=tempo=${tempo}:transients=crisp`, "-f", "f32le", "-ac", "1", "-ar", RATE, "-"], { maxBuffer: 1e8 }); return new Float32Array(raw.buffer.slice(raw.byteOffset, raw.byteOffset + raw.length)); };
const LEAD = 3 * 0.125, TURN = 0.346;
SOUNDS["fanfare.lead"] = stretched(TURN / LEAD).slice(0, LEAD * RATE);
SOUNDS["fanfare.rest"] = stretched(0.515 / 0.5).slice((TURN / (0.515 / 0.5)) * RATE);
play("fanfare.lead", 42 - LEAD, { gain: 1.3 }); event("fanfare.rest", 42, { gain: 1.3 }); thump(42, 1.5);
// Two steps up into the wall, under the end of the fanfare.
for (const [i, midi] of [50, 54].entries()) { soft("headquarters.claimed", midi, 43.5 + i * 0.25, { gain: 0.7 + i * 0.15 }); thump(43.5 + i * 0.25, 0.7 + i * 0.2); }
// The wall: one note for each look, in the voice of its own board, up to a chord.
const VOICES = ["transit", "transit", "transit", "classic", "classic", "lineage", "lineage", "lineage", "tower", "tower", "layers", "layers", "layers", "layers", "headquarters", "headquarters"];
const CLIMB = [55, 59, 62, 64, 67, 71, 74, 76, 67, 71, 74, 76, 79, 83, 86, 91];
for (const [i, design] of VOICES.entries()) {
  const at = 44 + (i < 8 ? i / 4 : 1 + i / 8);
  note(`${design}.claimed`, CLIMB[i], at, { gain: 0.95, pan: ((i % 4) - 1.5) * 0.4 });
  note(`${design}.ready`, CLIMB[i] + 12, at, { gain: 0.3, pan: ((i % 4) - 1.5) * 0.4 });
  if (i % 2 === 0) thump(at, 0.8 + i * 0.03); else tick(at);
}
// All 16 are lit at 47 s.
thump(47, 1.6);
for (const [i, midi] of [50, 57, 62, 66, 69, 72, 78].entries()) note("transit.joined", midi, 47 + i * 0.012, { gain: 0.5, pan: (i - 3) * 0.25 });
for (const at of [47.25, 47.5, 47.75, 47.875]) thump(at, 0.7);
for (const [at, midi] of [[44, 31], [45, 36], [46, 33], [47, 38]]) note("transit.joined", midi + 12, at, { gain: 1.1 });
// The end: one wide chord of G.
thump(48, 1.7);
for (const [i, midi] of [43, 55, 62, 67, 71, 74, 79].entries()) note("transit.joined", midi, 48 + i * 0.012, { gain: 0.75, pan: (i - 3) * 0.25 });
event("layers.allDone", 48, { gain: 0.8, pan: -0.3 }); event("tower.allDone", 48.5, { gain: 0.6, pan: 0.3 });

// Now what is behind the notifications: the beat and the tune. Both start low, are at their full level from Lineage on, and
// make way for each notification.
const near = at => Math.min(...news.map(when => (at < when - 0.05 ? (when - at) * 2 : Math.max(0, at - when))));
const dips = at => (at >= 21 && at < 22 ? 0.4 + (at - 21) * 0.6 : near(at) < 0.45 ? 0.45 : 1);
const quiet = process.argv.includes("--only-news");
if (!quiet) {
  for (const [at, sound] of beat) sound((at < 6 ? 0.3 : at < 16 ? 0.38 + ((at - 6) / 10) * 0.37 : 0.75) * dips(at));
  for (const [at, sound] of tune) sound((at < 16 ? 0.5 + ((at - 6) / 10) * 0.3 : 0.8) * dips(at));
}

// The room: combs and all-passes, a little different on each side.
function reverb(input, combs, passes) {
  const out = new Float64Array(input.length);
  for (const size of combs) { const line = new Float64Array(size); let soft = 0; for (let i = 0, p = 0; i < input.length; i++, p = (p + 1) % size) { const was = line[p]; soft = was * 0.7 + soft * 0.3; line[p] = input[i] + soft * 0.66; out[i] += was / combs.length; } }
  for (const size of passes) { const line = new Float64Array(size); for (let i = 0, p = 0; i < out.length; i++, p = (p + 1) % size) { const was = line[p], x = out[i]; out[i] = was - 0.5 * x; line[p] = x + 0.5 * out[i]; } }
  return out;
}
const wetL = reverb(room, [1687, 1861, 2053, 2251], [347, 113]), wetR = reverb(room, [1741, 1907, 2111, 2309], [367, 127]);
const bytes = Buffer.alloc(left.length * 8);
let peak = 0;
for (let i = 0; i < left.length; i++) {
  const t = i / RATE + (i / RATE < 19 ? 0 : 1);
  // The silence is cut into the room too.
  const open = t < 24.4 ? 1 : t < 24.6 ? (24.6 - t) / 0.2 : t < 26 ? 0 : t < 51 ? 1 : 52 - t;
  const pair = [left[i] + wetL[i], right[i] + wetR[i]].map(value => Math.tanh(value * 0.9) * open);
  peak = Math.max(peak, ...pair.map(Math.abs));
  bytes.writeFloatLE(pair[0], i * 8); bytes.writeFloatLE(pair[1], i * 8 + 4);
}
writeFileSync("/tmp/crew-score.f32", bytes);
// Measured first, then set to the loudness that feeds use, without pumping.
if (process.argv[2]) process.exit(writeFileSync(process.argv[2], bytes));
const input = ["-v", "info", "-f", "f32le", "-ac", "2", "-ar", RATE, "-i", "/tmp/crew-score.f32"], EQ = "highpass=f=55,equalizer=f=1800:t=q:w=0.8:g=4,highshelf=f=4500:g=5", target = "loudnorm=I=-14:TP=-1.5:LRA=11";
const { spawnSync } = await import("node:child_process");
const said = spawnSync("ffmpeg", [...input, "-af", `${EQ},${target}:print_format=json`, "-f", "null", "-"]).stderr.toString(), m = JSON.parse(said.slice(said.lastIndexOf("{"), said.lastIndexOf("}") + 1));
execFileSync("ffmpeg", ["-y", ...input.with(1, "error"), "-af", `${EQ},volume=6.88dB,alimiter=limit=0.84:level=false`, "-ar", RATE, "-c:a", "pcm_s16le", "public/score.wav"]);
console.log(`peak ${peak.toFixed(2)}, was ${m.input_i} LUFS, range ${m.input_lra}`);
