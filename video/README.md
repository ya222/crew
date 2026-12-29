# The launch video

A 51-second film of crew, made with [Remotion](https://www.remotion.dev) from the real boards. It comes in two shapes: wide
(1920x1080), and tall for phones (1080x1350).

To render it, you need Node.js 22 or later and FFmpeg with `rubberband`:

```bash
npm install
./render.sh wide    # or phone
```

The result is `out/crew-launch-wide.mp4` or `out/crew-launch-phone.mp4`. Rendered videos aren't in the repo. To look at the
film while you change it, run `node prepare.mjs`, and then `npx remotion studio`.

| File | Purpose |
| --- | --- |
| `storyboard.json` | The scenes, their captions, and when they happen |
| `src/timing.ts` | The camera, and which moment of the demo project each board shows |
| `src/Film.tsx` | Everything you see around the boards |
| `score.mjs` | The soundtrack, built from the sounds of the boards. It writes `public/score.wav` |
| `board-clock.js` | Lets the film decide what time it is on a board |
| `site/` | The boards and the demo project as they were when the film was made, so that later changes to them don't change it |
| `assets/` | The one recording that isn't from the boards. `SOURCES.txt` says where it comes from |
