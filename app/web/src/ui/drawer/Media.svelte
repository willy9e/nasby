<script lang="ts">
  // What's shown of a file at the top of its details: a picture, a document, a video or a song that plays there, its words, or a badge with its
  // extension. Under a finger that stays, photos.ts plays a Live Photo in .lbmedia, by data-live-src
  import { mediaOf, playHere, textOf } from "../../preview";
  import { isArchive } from "../../archive";
  import { pictureOf } from "../../items";
  import type { Item } from "../../types";
  import type { InPlace, PlayState } from "../../player";
  import Icon from "../Icon.svelte";
  let { it }: { it: Item } = $props();
  const m = $derived(mediaOf(it));
  let broken = $state(false), cover = $state(true);
  let film = $state.raw<InPlace>(), say = $state.raw<{ state: PlayState; why: string }>({ state: "idle", why: "" });
  const plays = (v: HTMLVideoElement) => { film = playHere(v, it, (state, why = "") => { say = { state, why }; }); };
</script>

{#snippet picture(src: string, badge: string | undefined)}
  {#if broken && badge !== undefined}<span class="badge-ext">{badge.slice(0, 5)}</span>{:else}<img {src} alt="" onerror={() => { broken = true; }}>{/if}
{/snippet}

{#if m}
  <div class="media">
    {#if m.as === "picture"}
      {#if m.live}<div class="lbmedia islive" data-live-src={m.live}>{@render picture(m.src, m.badge)}<span class="livebadge">LIVE</span></div><div class="muted small">Live Photo: press and hold to play.</div>
      {:else}{@render picture(m.src, m.badge)}{/if}
    {:else if m.as === "page"}<iframe src={m.src} title="Preview"></iframe>
    {:else if m.as === "film"}
      <!-- svelte-ignore a11y_media_has_caption (its file's own subtitles are in the player) -->
      <div class="pvvid"><video controls playsinline preload="metadata" poster="/api/thumb/{it.id}?size=large" {@attach plays}></video><div class="pvsay" role="status" hidden={say.state === "idle" || say.state === "playing"}>
        {#if say.state === "wait"}<Icon name="spin" />{" Getting this video ready…"}
        {:else if say.state === "convert"}<button class="sm primary" onclick={() => film?.play()}><Icon name="play" /> Play</button><span>The NAS converts it for this browser.</span>
        {:else if say.state === "failed"}<span>{say.why}</span><button class="sm" onclick={() => film?.play()}>Try again</button>{/if}</div></div>
    {:else}<div class="audiopv">{#if cover}<img src="/api/thumb/{it.id}?size=large" alt="" onerror={() => { cover = false; }}>{/if}<audio controls preload="none" src={m.src}></audio></div>{/if}
  </div>
{:else if it.text_preview && !isArchive(it)}
  <!-- (what's in an archive is told by Look inside, not listed a second time above its name) -->
  <pre>{textOf(it)}</pre>
{:else}<div class="media"><span class="badge-ext">{pictureOf(it).badge}</span></div>{/if}
