// Puts the boards into public/ and gives them the film's clock instead of the demo's.
import { cpSync, readFileSync, rmSync, writeFileSync } from "node:fs";
const OLD = '<script src="../board.js"></script>', to = "public/site";
rmSync(to, { recursive: true, force: true });
cpSync("site", to, { recursive: true });
cpSync("board-clock.js", `${to}/board-clock.js`);
for (const design of ["transit", "classic", "lineage", "tower", "layers", "headquarters"]) {
  const file = `${to}/${design}/board.html`, page = readFileSync(file, "utf8");
  if (!page.includes(OLD)) throw new Error(`${file} does not load board.js`);
  writeFileSync(file, page.replace(OLD, '<script src="../board-clock.js"></script>'));
}
