// What old code tells components. S (state.ts) is a plain object: a component that reads it isn't told when it changes. So whoever
// writes one of these goes through its setter in state.ts, which counts it here, and a component reads it with now(), and is drawn again.
// A field joins `times` with the first component that reads it. Old modules never import this file: tests run them in Node, where it can't be loaded.
import { S } from "./state";

const times = $state({ cfg: 0 });
type Told = keyof typeof times;

export const changed = (what: Told) => { times[what]++; };
export const now = <K extends Told>(what: K) => { void times[what]; return S[what]; };
