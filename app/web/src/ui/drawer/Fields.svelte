<script lang="ts">
  // A file's details as boxes, for who may change them. Each is saved as it's left. Its reminders are automations.ts's (Stage 5)
  import { dueOf } from "../../items";
  import { changeTags, saveItem, typesOf } from "../../preview";
  import { S } from "../../state";
  import { typeName } from "../../dom";
  import type { Item } from "../../types";
  import Icon from "../Icon.svelte";
  import OldHtml from "../OldHtml.svelte";
  let { it, typed, reminders }: { it: Item; typed: string; reminders: string } = $props();
  const due = $derived(dueOf(it.expires)), types = typesOf();

  const saves = (field: keyof Item) => (e: Event & { currentTarget: HTMLInputElement | HTMLSelectElement }) => void saveItem(it.id, { [field]: e.currentTarget.value.trim() });
  const addTag = (e: KeyboardEvent & { currentTarget: HTMLInputElement }) => {
    const box = e.currentTarget, tag = box.value.trim(); if (e.key !== "Enter" || !tag) return;
    e.preventDefault(); box.value = "";           // the next one can be typed while this one is on its way
    void changeTags(it.id, now => [...now, tag]).then(ok => { if (!ok && box.isConnected && !box.value) box.value = tag; });
  };
</script>

{#snippet type(t: string)}<option value={t} selected={it.doc_type === t}>{typeName(t)}</option>{/snippet}

<!-- (boxes.ts ties each of these labels to its box) -->
<!-- svelte-ignore a11y_label_has_associated_control -->
<div class="details">
  <div class="field span2"><label>Title</label><input data-d="title" value={it.title || ""} placeholder={it.name} onchange={saves("title")}></div>
  <div class="field"><label>Document type</label><select data-d="doc_type" onchange={saves("doc_type")}><option value="">(none)</option>{#each types.groups as g}<optgroup label={g.label}>{#each g.types as t}{@render type(t)}{/each}</optgroup>{/each}{#each types.rest as t}{@render type(t)}{/each}</select></div>
  <div class="field"><label>From</label><input data-d="correspondent" value={it.correspondent || ""} placeholder="Company or person" onchange={saves("correspondent")}></div>
  <div class="field"><label>Amount</label><input data-d="amount" inputmode="decimal" value={it.amount ?? ""} placeholder="0.00" onchange={saves("amount")}></div>
  <div class="field"><label>Document date</label><input data-d="doc_date" type="date" value={it.doc_date || ""} onchange={saves("doc_date")}></div>
  <div class="field span2"><label>{"Ends / due "}{#if due}<span class={due.look}>{due.text}</span>{/if}</label><input data-d="expires" type="date" value={it.expires || ""} onchange={saves("expires")}></div>
</div>
<div id="pvrem" class="pvrem"><OldHtml html={reminders} /></div>
<!-- svelte-ignore a11y_label_has_associated_control -->
{#if it.summary !== undefined}<div class="field"><label>{"Summary " + (it.locked ? "· edited" : "")}</label><textarea id="pvsum" rows="3" placeholder="No summary yet" value={it.summary || ""} onchange={e => void saveItem(it.id, { summary: e.currentTarget.value })}></textarea></div>{/if}
<!-- svelte-ignore a11y_label_has_associated_control -->
<div class="field"><label>Category</label><select id="pvcat" onchange={e => void saveItem(it.id, { category: e.currentTarget.value })}><option value="">(none)</option>{#each S.cfg.categories as c}<option selected={it.category === c}>{c}</option>{/each}</select></div>
<!-- svelte-ignore a11y_label_has_associated_control -->
<div class="field"><label>Tags</label><div class="tagbox" id="pvtags">{#each it.tags || [] as t}<span class="chip">{t}<button aria-label="Remove tag" onclick={() => void changeTags(it.id, now => now.filter(x => x !== t))}><Icon name="x" /></button></span>{/each}<input id="pvtag" placeholder="add tag, Enter" enterkeyhint="done" value={typed} onkeydown={addTag}></div></div>
{#if it.locked}<div class="small muted"><Icon name="lock" /> You've edited this file, so the AI won't overwrite its tags or category.</div>{/if}
