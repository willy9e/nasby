// What old code tells components. S (state.ts) is a plain object: a component that reads it isn't told when it changes. So whoever
// writes one of these goes through its setter in state.ts, which counts it here, and a component reads it with now(), and is drawn again.
// A field joins `times` with the first component that reads it. Of the old modules only state.ts imports this
// file: tests run old modules in Node, where it can't be loaded, and stand something else in for state.ts.
import { S } from "./state";

const times = $state({ cfg: 0, results: 0, layout: 0, sel: 0, selecting: 0, openItem: 0, bar: 0, atWork: 0, marked: 0 });
type Told = keyof typeof times;

export const changed = (what: Told) => { times[what]++; };
export const now = <K extends Told>(what: K) => { void times[what]; return S[what]; };
