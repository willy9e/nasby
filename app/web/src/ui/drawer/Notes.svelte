<script lang="ts">
  // What there is to say about a file before its details: the package it's about, a PDF that needs a password, how making it searchable went, where
  // Review would move it, and damage
  import type { Address } from "../../api-types";
  import { openLocked, restoreOriginal, skipLocked } from "../../preview";
  import { can, mayOpen, runsIt } from "../../router";
  import type { Item } from "../../types";
  import Icon from "../Icon.svelte";
  let { it }: { it: Item } = $props();
  const s = $derived(it.shipping), made = $derived(it.conversion);
  const addressOf = (a: Address) => [a.name, a.company, a.street, [a.city, a.state, a.zip].filter(Boolean).join(" "), a.country].filter(Boolean).join(", ");
  let password = $state(""), reading = $state(false);
  let box = $state<HTMLInputElement>();
  async function read(e: SubmitEvent) {
    e.preventDefault();
    if (!password) { box?.focus(); return; }
    reading = true;
    await openLocked(it.id, password);
    reading = false;
  }
</script>

{#snippet who(label: string, a: Address | undefined)}{#if a}<div><span class="muted">{label}</span>{" " + addressOf(a)}</div>{/if}{/snippet}

{#if s}
  <div class="note small shipnote"><div class="row"><div class="grow"><b>{s.carrier_name + (s.service ? ` ${s.service}` : "")}</b>{#if s.direction}{" "}<span class="chip">{s.direction}</span>{/if}{#if s.number}<br><code>{s.number}</code>{/if}</div>
    {#if s.url}<a class="btn primary sm" href={s.url} target="_blank" rel="noopener noreferrer" title={s.direct ? `Opens ${s.carrier_name}'s own page with this number` : "Opens 17TRACK, which follows this carrier's packages"}>Track package</a>{/if}</div>
    {@render who("From", s.from)}{@render who("To", s.to)}{#if s.weight}<div class="muted">{s.weight}</div>{/if}</div>
{/if}
{#if it.pdf_lock === "open"}
  <div class="note small"><Icon name="lock" /> This PDF has a password. Nasby read it with the one you typed, which wasn't saved.</div>
{:else if it.pdf_lock && !can("organize", it.path)}
  <div class="note small"><Icon name="lock" /> This PDF needs a password, so it's filed by its name.</div>
{:else if it.pdf_lock}
  <form class="note small" id="pvlock" onsubmit={read}><div><Icon name="lock" />{" "}<b>This PDF needs a password.</b>{" " + (it.pdf_lock === "skip" ? "You skipped it, so it's filed by its name. You can still type the password." : "Type it to have the file read and filed, or skip it to leave it filed by its name.")}</div>
    <div class="row" style="margin-top:8px"><input id="pvlockpw" type="password" autocomplete="off" maxlength="1024" placeholder="The PDF's password" aria-label="The PDF's password" style="flex:1;min-width:140px" bind:value={password} bind:this={box}><button class="primary sm" type="submit" disabled={reading}>Read it</button>{#if it.pdf_lock === "ask"}<button class="sm" type="button" disabled={reading} onclick={() => skipLocked(it.id)}>Skip</button>{/if}</div>
    <div class="muted" style="margin-top:6px">The password is used once and not saved. The file stays locked; its words are kept in Nasby so Search finds them.</div></form>
{/if}
{#if it.ocr_state === "queued"}<div class="note small">Making this a searchable PDF… (a minute or two)</div>{/if}
{#if it.ocr_state === "failed" && !it.pdf_lock}<div class="note small err">Couldn't make it searchable: {it.ocr_error || ""}</div>{/if}
{#if made}
  <div class="note small">Searchable PDF made by Nasby. The original is kept in <code>{made.original}</code>{". "}{#if runsIt()}<button class="sm" onclick={() => restoreOriginal(it.id, made.id)}>Restore original</button>{/if}</div>
{/if}
{#if it.suggestion}<div class="note small">Suggested move to <b>{it.suggestion.to_path}</b>{", waiting in "}{#if mayOpen("review")}<a href="#/review">Review</a>{:else}Review{/if}.</div>{/if}
{#if it.damaged}<div class="note small err"><Icon name="shield" />{" The bit-rot check found this file changed without being saved, or couldn't read it: a sign of damage." + (mayOpen("status") ? " " : "")}{#if mayOpen("status")}<a href="#/status">See Status</a>.{/if}</div>{/if}
