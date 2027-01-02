// A list in a component is drawn by keys, and a key that comes twice stops the page
/** Each with a key that comes once: the second of a name gets one of its own */
export function keyed<T>(list: T[], of: (x: T) => string) {
  const times = new Map<string, number>();
  return list.map(x => { const name = of(x), nth = times.get(name) ?? 0; times.set(name, nth + 1); return { x, key: nth ? `${nth}\n${name}` : name }; });
}
