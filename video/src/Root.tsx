import { Composition } from "remotion";
import board from "../storyboard.json";
import { CUT } from "./timing";
import { Film, Filmed, TILE_FPS, WALL_FROM } from "./Film";
const { durationSec, fps, width, height } = board.meta;
export const Root = () => (
  <>
    <Composition id="Launch" component={Film} durationInFrames={durationSec * fps} fps={fps} width={width} height={height} />
    <Composition id="Phone" component={Film} durationInFrames={durationSec * fps} fps={fps} width={1080} height={1350} />
    <Composition id="Tile" component={Filmed} durationInFrames={Math.ceil((durationSec + CUT - WALL_FROM) * TILE_FPS)} fps={TILE_FPS} width={1600} height={900} defaultProps={{ i: 0 }} />
  </>
);
