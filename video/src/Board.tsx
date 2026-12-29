import { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";
import { cancelRender, continueRender, delayRender, staticFile } from "remotion";
import { BOARD } from "./timing";

type Film = { tick: (seconds: number, moment: number, look: string) => Promise<void> };

// One real board, drawn for exactly this moment of the film. Nothing is filmed until it says that it is ready.
export const Board = ({ design, look, seconds, moment }: { design: string; look: string; seconds: number; moment: number }) => {
  const frame = useRef<HTMLIFrameElement>(null), queue = useRef(Promise.resolve());
  const [film, setFilm] = useState<Film | null>(null);
  const [loading] = useState(() => delayRender(`load ${design} ${look}`));
  useEffect(() => () => continueRender(loading), [loading]);
  const loaded = useCallback(() => {
    const found = (frame.current!.contentWindow as Window & typeof globalThis & { eval: (code: string) => Film }).eval("crewFilm");
    setFilm(found);
  }, []);
  useLayoutEffect(() => {
    if (!film) return;
    const handle = delayRender(`draw ${design} ${look} at ${moment}`);
    queue.current = queue.current.then(() => film.tick(seconds, moment, look)).then(
      () => { continueRender(handle); continueRender(loading); },
      cancelRender,
    );
  }, [film, seconds, moment, look, design, loading]);
  return <iframe ref={frame} onLoad={loaded} src={`${staticFile(`site/${design}/board.html`)}?look=${look}`} title={`${design} ${look}`} style={{ ...BOARD, border: 0, display: "block" }} />;
};
