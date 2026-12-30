import type { Shot } from "./shots";

export interface Viewing {
  /** What can be gone through, in order; asked anew at each step, as more may have come */
  shots: () => Shot[];
  /** The key of the one to begin with */
  at: string;
  /** Brings the ones after the last there is. Whether any came */
  more?: () => Promise<boolean>;
  /** It was closed at this one: scroll there and give it the focus */
  closed?: (key: string) => void;
  /** This one was moved to the Trash */
  gone?: (key: string) => void;
}
export function openViewer(_v: Viewing): void {}
