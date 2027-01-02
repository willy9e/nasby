<script lang="ts">
  // For tests/test_home_page.py only: ui/HomeCard with a line of text in it, to hold it against homeCard (home.ts)
  import HomeCard from "@core/ui/HomeCard.svelte";
  let { title, href, cls, text }: { title: string; href: string; cls?: string; text: string } = $props();
</script>

<HomeCard {title} {href} {cls}><p>{text}</p></HomeCard>
