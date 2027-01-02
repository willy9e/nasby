"""What the player's Quality menu calls a video's size (app/web/src/player-size.ts), run in Node."""
import json
import os
import subprocess

from web_render import ROOT, node

RUN = """
const { sizeName, qualities } = await import(process.argv[1]);
const asked = JSON.parse(process.argv[2]);
console.log(JSON.stringify(asked.map(a => a.length == 2 ? sizeName(...a) : qualities({ width: a[0], height: a[1] }, a[2], a[3]))));
"""


def _ask(*asked):
    argv, env = node()
    r = subprocess.run([*argv, "--no-warnings", "--experimental-strip-types", "--input-type=module", "-e", RUN,
                        os.path.join(ROOT, "app", "web", "src", "player-size.ts"), json.dumps(asked)], capture_output=True, text=True, timeout=60, env=env)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


def test_a_wide_film_is_named_by_the_screen_its_made_for():
    """A 4K film in a wide picture is 3840 by 1608, and the menu said "1608p": it read as if the film had been made smaller."""
    assert _ask([3840, 1608], [3840, 2160], [4096, 1716], [2560, 1072], [1920, 800], [1920, 1080], [1920, 1088], [1280, 534], [1280, 720], [854, 480]) == [
        2160, 2160, 2160, 1440, 1080, 1080, 1080, 720, 720, 480]
    # a tall or an unusual picture keeps its own height, and one whose width isn't known goes by its height
    assert _ask([1440, 1080], [720, 576], [1080, 1920], [None, 1608], [None, None]) == [1080, 576, 1920, 1608, 0]


def test_the_menu_says_that_size_and_offers_the_smaller_ones():
    wide, as_is, converted = [3840, 1608], True, False
    assert _ask([*wide, 2160, as_is], [*wide, 2160, converted], [*wide, 1080, converted], [*wide, 1080, as_is]) == [
        {"top": "Original (2160p)", "smaller": [1080, 720, 480]}, {"top": "Best (2160p)", "smaller": [1080, 720, 480]},
        {"top": "Best (1080p)", "smaller": [720, 480]}, {"top": "Original (2160p)", "smaller": [1080, 720, 480]}]
    assert _ask([1920, 800, 2160, as_is], [1920, 1080, 1080, converted], [1920, 1100, 2160, as_is], [1280, 534, 1080, converted], [None, None, 1080, as_is]) == [
        {"top": "Original (1080p)", "smaller": [720, 480]}, {"top": "Best (1080p)", "smaller": [720, 480]},
        {"top": "Original (1080p)", "smaller": [720, 480]},            # never "1080p, less data" under a film that's called 1080p
        {"top": "Best (720p)", "smaller": [480]}, {"top": "Original", "smaller": []}]
