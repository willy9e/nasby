<script module lang="ts">
  // For tests/test_drawer.py only: a file's details, or what's in an archive, as an account with these options sees them
  import { register } from "@core/addons";
  import type { Open } from "@core/archive";
  import { facesHTML } from "@core/people";
  import { partsHTML } from "@core/shots";
  import { S, setCfg, setOptions } from "@core/state";
  import type { Config, Item } from "@core/types";
  register({ id: "made-up", name: "Made up", roles: { editor: ["things"] }, drawer: () => '<button data-act="madeUp">Made-up button</button>' });
</script>

<script lang="ts">
  import Archive from "@core/ui/drawer/Archive.svelte";
  import Drawer from "@core/ui/drawer/Drawer.svelte";
  interface Props { it: Item; me?: Config["me"]; cfg?: Partial<Config>; ui?: Record<string, unknown>; phone?: boolean; typed?: string; inside?: Partial<Open>; ticked?: number[]; what?: "details" | "archive" | "faces" | "parts"; faces?: Parameters<typeof facesHTML>[0] }
  let { it, me, cfg = {}, ui = {}, phone = false, typed = "", inside = {}, ticked = [], what = "details", faces = [] }: Props = $props();
  globalThis.matchMedia = (() => ({ matches: phone })) as unknown as typeof matchMedia;
  globalThis.location = { hash: "#/home" } as Location;
  setCfg({ me: me ?? S.cfg.me, categories: ["Home", "Bills"], doc_types: ["bill", "other"], doc_type_groups: [{ label: "Money", types: ["bill"] }], archive_exts: [".zip"], thumb_exts: [".docx", ".jpg"], ...cfg });
  setOptions(ui as Config["ui"], {});
  const open = { id: it.id, drawn: () => {}, filter: "", busy: false, viewing: 0, stop: new AbortController(), ...inside, picked: new Set(ticked) };
</script>

{#if what === "archive"}<Archive {it} c={open} n={0} />{:else if what === "faces"}{@html facesHTML(faces)}{:else if what === "parts"}{@html partsHTML(it)}{:else}<Drawer {it} {typed} />{/if}
