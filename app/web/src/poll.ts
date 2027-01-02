// While the NAS is at work on what a page shows, the page asks again by itself
/** Asks every 15 s until it's stopped, and gives what stops it. A tab that's out of sight asks nothing until it's shown. A missed
 *  answer isn't said: the page stays as it is, and it's asked again later */
export function askAgain(ask: () => Promise<void>) {
  let timer: ReturnType<typeof setTimeout>, over = false;
  // Asked for again whatever came of it: when the page was drawn anew meanwhile, the answer is dropped and no new data comes.
  // New data ends this run before it gets here (`over`)
  const later = (ms: number) => { if (!over) timer = setTimeout(look, ms); };
  const look = () => {
    if (document.hidden) { later(4000); return; }
    ask().then(() => later(15000), () => later(15000));
  };
  later(15000);
  return () => { over = true; clearTimeout(timer); };
}
