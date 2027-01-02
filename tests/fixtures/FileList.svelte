<script module lang="ts">
  // For tests/test_file_list_parts.py only: a list of files, a file's menu and the bar for what's ticked, from the parts or (`text`) as the pages that
  // haven't moved put them together, with this account's options and what's ticked and open
  import { dueChip, extBadge, itemsHTML, layoutButtons, thumbHTML, type Bar } from "@core/items";
  import { fileMenu, fileRows, fileRowsHTML, folderMenu, folderRows } from "@core/filemenu";
  import { S, setBar, setLayout, setMe, setOpenItem, setOptions, setResults, setSel, setSelecting } from "@core/state";
  import type { Config, Item } from "@core/types";
</script>

<script lang="ts">
  import ItemList from "@core/ui/ItemList.svelte";
  import ListOrGrid from "@core/ui/ListOrGrid.svelte";
  import Menu from "@core/ui/Menu.svelte";
  import SelBar from "@core/ui/SelBar.svelte";
  import Thumb from "@core/ui/Thumb.svelte";
  interface Props {
    what: "list" | "views" | "thumb" | "menu" | "folder" | "bar"; text?: boolean; me?: Config["me"]; ui?: Record<string, unknown>; files?: Item[]; route?: "browse" | "search";
    layout?: string; ticked?: number[]; picking?: boolean; open?: number; here?: Parameters<typeof fileMenu>[1]; bar?: Bar; locked?: boolean;
  }
  let { what, text = false, me, ui = {}, files = [], route = "browse", layout = "list", ticked = [], picking = false, open, here = {}, bar, locked = false }: Props = $props();
  globalThis.location = { hash: `#/${route}` } as Location;
  if (me) setMe(me);
  setOptions(ui as Config["ui"], {}); S.cfg.thumb_exts = [".mp4"];
  setLayout(layout); setResults(files); setSel(ticked); setSelecting(picking); setOpenItem(open ?? null); setBar(bar ?? null);
  const rows = () => fileRows(fileMenu(files[0]!, here), files[0]!, { select: () => 1 });
  const old = () => what === "list" ? itemsHTML(S.results) : what === "views" ? layoutButtons() : what === "thumb" ? thumbHTML(files[0]!) + extBadge(files[0]!) + dueChip(files[0]!.expires)
    : fileRowsHTML(fileMenu(files[0]!, here), files[0]!, { select: () => 1 });
</script>

{#if text}{@html old()}
{:else if what === "list"}<ItemList items={S.results} {route} />
{:else if what === "views"}<ListOrGrid />
{:else if what === "thumb"}<Thumb it={files[0]!} />
{:else if what === "menu"}<Menu rows={rows()} />
{:else if what === "folder"}<Menu rows={folderRows(folderMenu(files[0]!.path, locked), files[0]!.path)} />
{:else}<SelBar />{/if}
