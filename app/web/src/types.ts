import type { AskAction, AskApplied, Me } from "./api-types";
import type { SettingValues } from "./settings-types";
// Types the browser code shares. The shapes of the server's main replies come from
// app/nasby/schemas.py (generated into api-types.ts, and checked against real replies in the
// tests). The rest below are replies not yet in schemas.py, and the page's own types.
export type * from "./api-types";
import type { PrefValues } from "./prefs-types";

export type ISODate = string;           // "2026-12-21"
export type ISOTime = string;           // "2026-12-21T15:03:00+00:00"



export interface Config {
  update_available?: boolean;
  update_latest?: string;
  version?: string;
  setup_done?: boolean;
  has_password?: boolean;
  doc_types?: string[];
  doc_type_groups?: { label: string; types: string[] }[];
  vision_mode?: string;
  categories: string[];
  immich?: boolean;
  immich_url?: string;
  media_tabs?: string;
  music_menu?: boolean;
  library_menu?: boolean;
  pictures?: boolean; places?: boolean;
  move_waiting?: boolean;
  hold?: boolean;
  thumb_exts?: string[];
  /** Endings of the compressed files that can be looked into and unpacked */
  archive_exts?: string[];
  me?: Me;
  inbox?: string; inbox_off?: boolean;
  alerts?: boolean;
  /** Browsers and phones can be told of things (push.py) */
  push?: boolean;
  /** Photos can be favorites, and archived (marks.py) */
  photo_marks?: boolean;
  /** When and where photos were taken, and their stars, can be set (photo_details.py) */
  photo_details?: boolean;
  /** Photos can be filtered by stars, place, camera and lens */
  photo_filters?: boolean;
  /** Installed add-ons, whose web.js the page loads */
  addons?: { id: string; name: string; version: string }[];
  /** This account's interface options (prefs.ts), and what the owner locked on it */
  ui?: PrefValues;
  ui_locked?: Record<string, unknown>;
  /** Other volumes indexed as top-level folders (Settings → Drives & folders) */
  drives?: string[];
}





/** /api/settings */
export interface SettingsState {
  values: SettingValues; setup_done: boolean; has_password: boolean; version: string; data_root: string; embed_dim: number;
  doc_types: string[]; top_folders: string[];
  /** How many files Automatic reads at once on this NAS */
  extract_workers_fit: number;
}


export interface Share { id: number; url: string | null; path: string; is_dir: boolean; note: string; download: boolean; created_at: ISOTime; created_by: string; expires_at: ISOTime | null; revoked_at: ISOTime | null; views: number; downloads?: number | null; visitors?: number; opens30?: number; downloads30?: number; last_used: ISOTime | null; live: boolean; stopped?: string; reach?: Reach }
/** Who can open an address: anyone, or only those on the owner's Tailscale or home network */
export type Reach = "public" | "private";
/** The address shared links get, and how trying it went (public.py) */
export interface ShareCheck { state: "links" | "all" | "signin" | "other" | "away"; said: string; at: ISOTime }
export interface ShareAddress { url: string; by: "typed" | "cloudflare" | "pangolin" | ""; reach: Reach; can_set: boolean; check?: ShareCheck | null }
export interface Passkey { id: number; name: string; rp_id: string; created_at: ISOTime; last_used: ISOTime | null }
export interface Session { id: string; ip: string | null; agent: string | null; created: ISOTime; last_seen: ISOTime; current: boolean; who?: string }
export interface ActivityRow { id: number; at: ISOTime; kind: string; detail: string; ip: string | null; agent: string | null; who: string }
export interface SimilarGroup { best: number; bytes_saved: number; photos: { id: number; path: string; name: string; sharp: number; px: number | null; size: number; sensitive?: boolean; live_id?: number; edit_id?: number; edit_v?: number; edit_live_id?: number }[] }
/** `folder`: the one a question was asked about, with "Only in <folder>" */
export interface ChatMsg { role: "user" | "assistant"; content: string; folder?: string; pending?: boolean; error?: string; action?: AskAction; request?: string; applied?: AskApplied; undone?: boolean; sources?: { n: number; id: number; title: string; path: string; amount?: number | null; date?: string | null }[]; totals?: AskTotals; photos?: AskPhoto[] }
/** A photo Ask found by what's in it */
export interface AskPhoto { id: number; name: string; kind: string | null; sensitive?: boolean | null; live_id?: number; edit_id?: number; edit_live_id?: number }
export interface AskTotals { words: string[]; years: number[]; days?: [string, string][]; n: number; sum: number; by_year: Record<string, number>; capped: boolean; items: { id: number; title: string; amount: number; date: string | null; n?: number }[] }

/** The element a click with data-act came from. Buttons, links, inputs and selects all arrive here, so
 *  it's typed as an input: dataset works on all of them, value/checked/files only matter for inputs. */
export type ActEl = HTMLInputElement;
export type Action = (el: ActEl, e: Event) => unknown;
export type Actions = Record<string, Action>;
export type Params = Record<string, string>;
/** One line of /api/ask's streamed answer */
export interface AskChunk { photos?: AskPhoto[]; sources?: ChatMsg["sources"]; totals?: AskTotals; t?: string; error?: string; done?: boolean }
/** /api/locked/list: what's inside a locked folder (it isn't indexed, so these are plain files) */
export interface LockedFile { name: string; path: string; size: number; mtime: number; ext: string }
export interface LockedList { folders: { name: string; mtime: number }[]; files: LockedFile[] }
/** /api/fs/move and /api/fs/trash. `missing`: how many of them weren't there (any more); not sent when all were */
export interface FsResult { moved?: number; trashed?: number; missing?: number; errors: string[]; /** Move: a file that got another path than the folder and its own name, by its number */ places?: Record<string, string> }
/** /api/suggestions/{id}/approve. `errors`: a file of the photo that didn't come with it */
export interface Approved { to_path: string; errors?: string[] }
/** A count or byte total straight from SQL (a big sum can arrive as a string) */
export type SqlNum = number | string;
/** /api/config-backup/preview: what loading a settings file would do */
export interface CfgCount { in_file: number; add?: number; /** With Replace: how many are here now, and go */ here?: number; /** The add-on the file's need, when it isn't added here: none of them is loaded */ needs?: string;
  /** Filing rules that aren't loaded, for the folder they file into, each with what Rules says of that folder */ left_out?: { name: string; why: string }[] }
export interface ConfigPlan {
  made: string | null; nasby: string | null; replace: boolean; has_secrets: boolean; secrets_opened: boolean;
  settings: { in_file: number; change: string[]; skipped: string[] };
  rules: CfgCount; saved_searches: CfgCount; properties: CfgCount; playlists: CfgCount; review_views: CfgCount; play_positions: CfgCount;
  /** The folders the file says are locked, and how many of them aren't locked here yet. null: it doesn't say (a file from before, or an Admin's) */
  locked_folders: CfgCount | null;
  files_found: { of: number; found: number }; browser: boolean;
}
/** A passkey ceremony's options as the server sends them: the binary parts are base64url text */
export type B64 = string;
export interface CreationOptionsJSON extends Omit<PublicKeyCredentialCreationOptions, "challenge" | "user" | "excludeCredentials"> {
  challenge: B64; user: Omit<PublicKeyCredentialUserEntity, "id"> & { id: B64 }; excludeCredentials?: (Omit<PublicKeyCredentialDescriptor, "id"> & { id: B64 })[];
}
export interface RequestOptionsJSON extends Omit<PublicKeyCredentialRequestOptions, "challenge" | "allowCredentials"> {
  challenge: B64; allowCredentials?: (Omit<PublicKeyCredentialDescriptor, "id"> & { id: B64 })[];
}

// Here and not in ui/Menu.svelte: plain tsc, which the image is built with, can't take a type from a .svelte file
/** A line of a menu: a button, or with `href` a link. What it does is its own (`press`), or an action of the old pages by its name (`act`, with what
 *  that reads of the button in `data`): one of the two */
export interface MenuRow {
  icon: string; label: string; press?: () => unknown; danger?: boolean; disabled?: boolean; href?: string; download?: boolean; title?: string;
  act?: string; data?: Record<`data-${string}`, string | number>;
  /** The first of its group: a line is drawn above it */
  first?: boolean;
  /** Its words, where they're known only a moment after the menu has opened */
  later?: () => Promise<string | null>;
}
