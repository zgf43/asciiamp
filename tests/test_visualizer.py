from types import SimpleNamespace

import numpy as np
import pytest
import soundfile as sf

from asciiamp.engine import TAP_FRAMES
from asciiamp.rhythm import Hit
from asciiamp.visualizer import (
    FINE_MODES, HIGHLIGHT, MODES, SPACE, Bars, Halo, Spectrum, Visualizer, Waveform, blank, dots,
    window_size,
)

DT = 1 / 30


def tone(hz, rate=44100, level=0.5):
    return (level * np.sin(2 * np.pi * hz * np.arange(window_size(rate)) / rate)).astype(
        np.float32
    )


# --------------------------------------------------------------- spectrum


@pytest.mark.parametrize("rate", [22050, 44100, 48000, 96000])
@pytest.mark.parametrize("hz", [60, 150, 440, 1000, 5000, 9000])
def test_a_tone_lights_up_its_own_band(rate, hz):
    spectrum = Spectrum()
    for _ in range(10):
        spectrum.update(tone(hz, rate), rate, 32, DT)
    loudest = int(spectrum.levels.argmax())
    expected = int(np.searchsorted(spectrum.edges, hz)) - 1
    assert abs(loudest - expected) <= 1
    assert spectrum.levels[loudest] > 0.85


def test_bands_are_log_spaced():
    spectrum = Spectrum()
    spectrum.update(tone(440), 44100, 40, DT)
    ratios = spectrum.edges[1:] / spectrum.edges[:-1]
    assert np.allclose(ratios, ratios[0]) and ratios[0] > 1


def test_silence_is_empty():
    spectrum = Spectrum()
    spectrum.update(np.zeros(4096, np.float32), 44100, 32, DT)
    assert not spectrum.levels.any()


def test_bars_rise_fast_and_fall_smoothly():
    spectrum = Spectrum()
    for _ in range(3):
        spectrum.update(tone(1000), 44100, 32, DT)
    band = int(spectrum.levels.argmax())
    assert spectrum.levels[band] > 0.8
    history = [spectrum.levels[band]]
    for _ in range(60):
        spectrum.update(np.zeros(4096, np.float32), 44100, 32, DT)
        history.append(spectrum.levels[band])
        assert spectrum.peaks[band] >= spectrum.levels[band]
    steps = -np.diff(history)
    assert (steps >= 0).all() and steps.max() < 0.12
    assert history[-1] == 0


def test_falloff_does_not_depend_on_the_frame_rate():
    def level_after_a_fifth_of_a_second(fps):
        spectrum = Spectrum()
        for _ in range(fps):
            spectrum.update(tone(1000), 44100, 32, 1 / fps)
        for _ in range(fps // 5):
            spectrum.update(np.zeros(4096, np.float32), 44100, 32, 1 / fps)
        return spectrum.levels.max()

    slow, fast = (level_after_a_fifth_of_a_second(fps) for fps in (15, 60))
    assert slow == pytest.approx(fast, abs=0.06)


# ----------------------------------------------------------------- frames


@pytest.mark.parametrize("mode", MODES)
@pytest.mark.parametrize("size", [(1, 1), (2, 1), (1, 9), (7, 3), (76, 7), (240, 60)])
def test_every_mode_fits_every_size_in_ascii(mode, size):
    width, height = size
    visualizer = of(mode)
    noise = np.random.default_rng(0).normal(size=4096).astype(np.float32)
    for samples in (noise, noise * 0, tone(100), noise * 100):
        frame = visualizer.draw(samples, 44100, width, height, DT)
        assert frame.chars.shape == frame.colors.shape == (height, width)
        assert frame.chars.min() >= 32 and frame.chars.max() < 127
        assert frame.colors.max() <= HIGHLIGHT
        for row in range(height):
            text = "".join(piece for piece, _ in frame.runs(row))
            assert text == frame.chars[row].tobytes().decode()


@pytest.mark.parametrize("mode", FINE_MODES)
@pytest.mark.parametrize("size", [(1, 1), (2, 1), (1, 9), (7, 3), (76, 7), (240, 60)])
def test_dots_fit_every_size(mode, size):
    width, height = size
    visualizer = of(mode)
    visualizer.unicode = True
    noise = np.random.default_rng(0).normal(size=4096).astype(np.float32)
    for samples in (noise, noise * 0, tone(100), noise * 100):
        frame = visualizer.draw(samples, 44100, width, height, DT)
        assert frame.chars.shape == frame.colors.shape == (height, width)
        shown = frame.chars[frame.chars != SPACE]
        assert ((shown > 0x2800) & (shown <= 0x28FF)).all()
        assert frame.colors.max() <= HIGHLIGHT
        for row in range(height):
            text = "".join(piece for piece, _ in frame.runs(row))
            assert text == "".join(map(chr, frame.chars[row]))
    visualizer.unicode = False  # and back
    assert visualizer.draw(noise, 44100, width, height, DT).chars.max() < 127


def test_dots_are_where_the_picture_is():
    frame = blank(4, 8)
    for row, column in ((0, 0), (3, 1), (4, 2), (7, 3)):
        frame.chars[row, column], frame.colors[row, column] = ord("#"), row + 1
    packed = dots(frame, b"")
    assert packed.runs(0) == [("\u2881 ", 4)] and packed.runs(1) == [(" ", 0), ("\u2881", 8)]


def test_loud_bars_go_from_green_to_red():
    bars = Bars()
    for _ in range(10):
        frame = bars.draw(tone(1000, level=0.9), 44100, 80, 12, DT)
    column = (frame.chars == ord("#")).sum(axis=0).argmax()
    solid = frame.colors[frame.chars[:, column] == ord("#"), column]
    assert len(solid) > 8 and (np.diff(solid.astype(int)) < 0).all()  # top is redder


def test_waveform_is_flat_in_silence_and_steady_for_a_tone():
    wave = Waveform()
    quiet = wave.draw(np.zeros(4096, np.float32), 44100, 60, 9, DT)
    assert ((quiet.chars != SPACE).sum(axis=0) == 1).all()
    wave = Waveform()
    first = second = None
    long_tone = np.sin(2 * np.pi * 200 * np.arange(20000) / 44100).astype(np.float32)
    for start in range(0, 10000, 777):  # the window moves, the picture must not
        first, second = second, wave.draw(
            long_tone[start : start + 4096], 44100, 60, 9, DT
        )
    assert (first.chars == second.chars).mean() > 0.95


@pytest.mark.parametrize("mode", ["sakura", "lanterns", "lofi", "cats"])
def test_the_quiet_pictures_never_flash(mode, music):
    song, rate = sf.read(music / "02.flac", dtype="float32")
    song, visualizer = song.mean(axis=1), of(mode)
    filled = []
    for at in range(0, len(song) - 4096, rate // 30):
        frame = visualizer.draw(song[at : at + 4096], rate, 92, 28, DT)
        filled.append(np.isin(frame.chars, list(b"#%&@o*")).mean())
    jumps = np.abs(np.diff(filled[30:]))
    assert jumps.max() < 0.02  # of the whole picture


@pytest.mark.parametrize("size", [(1, 1), (2, 1), (1, 9), (7, 3), (76, 7), (96, 23), (240, 60)])
def test_the_cherry_tree_in_dots(size, music):
    song, rate = sf.read(music / "02.flac", dtype="float32")
    song, visualizer = song.mean(axis=1), of("sakura")
    plain = visualizer.draw(song[:4096], rate, *size, DT)
    assert plain.chars.dtype == np.uint8
    visualizer.unicode, light = True, []
    for at in range(0, len(song) - 4096, rate // 30):
        frame = visualizer.draw(song[at : at + 4096], rate, *size, DT)
        points = np.where(frame.chars > 0x2800, frame.chars.astype(int) - 0x2800, 0)
        light.append(sum((points >> bit) & 1 for bit in range(8)).mean() / 8)
        assert frame.chars.shape == size[::-1] and frame.colors.max() <= HIGHLIGHT
        "".join(text for row in range(size[1]) for text, _ in frame.runs(row))
    if size[0] > 90:
        assert light[-1] > 0.05 and np.abs(np.diff(light[30:])).max() < 0.02  # calm


@pytest.mark.parametrize("mode", ["train", "city", "lanterns", "lofi", "cats"])
@pytest.mark.parametrize("size", [(1, 1), (2, 1), (1, 9), (7, 3), (76, 7), (96, 23), (240, 60)])
def test_drawn_pictures_switch_to_unicode_and_back(mode, size):
    visualizer = of(mode)
    noise = np.random.default_rng(0).normal(size=4096).astype(np.float32)
    for unicode in (False, True, False):
        visualizer.unicode = unicode
        for samples in (noise, noise * 0, tone(100)) * 4:
            frame = visualizer.draw(samples, 44100, *size, DT)
            assert frame.chars.shape == frame.colors.shape == size[::-1]
            assert frame.colors.max() <= HIGHLIGHT
            assert unicode or frame.chars.dtype == np.uint8
            for row in range(size[1]):
                text = "".join(piece for piece, _ in frame.runs(row))
                assert text == "".join(map(chr, frame.chars[row]))


def channels(under):
    return np.stack([under >> 16, under >> 8 & 255, under & 255], axis=-1)


@pytest.mark.parametrize("mode", MODES)
def test_light_is_calm_and_fits_every_size(mode, music):
    song, rate = sf.read(music / "02.flac", dtype="float32")
    song, visualizer = song.mean(axis=1), of(mode)
    visualizer.unicode = True
    halo = Halo("#101010", "#101010", ["#404040", *["#40ff40"] * 16, "#ffffff"])
    for size in [(1, 1), (7, 3), (92, 28)]:
        light = []
        for at in range(0, len(song) - 4096, rate // 30):
            frame = visualizer.draw(song[at : at + 4096], rate, *size, DT)
            halo.update(frame, DT)
            light.append(channels(halo.under))
            assert halo.under.shape == (2 * size[1], size[0])
            assert halo.paint(frame).shape == size[::-1]
    light = np.array(light[30:])
    assert light.max() < 0x10 + 0.27 * 255  # letters stay easy to read
    assert np.abs(np.diff(light.mean(axis=(1, 2, 3)))).max() < 3  # of 255: it never flashes


def test_light_is_around_what_is_bright():
    frame = blank(40, 11)
    halo = Halo("#101010", "#101010", ["#404040", *["#40ff40"] * 16, "#ff0000"])
    for _ in range(60):
        halo.update(frame, DT)
    assert (halo.under == 0x101010).all()
    frame.chars[4:7, 8:12], frame.colors[4:7, 8:12] = ord("#"), HIGHLIGHT
    for _ in range(60):
        halo.update(frame, DT)
    red, green, _ = np.moveaxis(channels(halo.under), -1, 0)
    assert red[11, 10] > red[11, 15] > red[11, 20] > 0x10 and halo.under[11, 39] == 0x101010
    assert green.max() <= 0x10
    two, above, below = halo.unpack(int(halo.paint(frame)[2, 10]))  # an empty spot over it
    assert two and above == halo.under[4, 10] and below == halo.under[5, 10] > above
    two, color, _ = halo.unpack(int(halo.paint(frame)[5, 10]))
    assert not two and color == HIGHLIGHT


def of(mode):
    visualizer = Visualizer()
    visualizer.mode = mode
    return visualizer


def kick(level=0.9):
    return sum(tone(hz, level=level / 3) for hz in (50, 80, 120))


@pytest.mark.parametrize("mode", MODES)
@pytest.mark.parametrize("fps", [10, 30, 60])
def test_every_mode_shows_music_and_comes_to_rest(mode, fps):
    visualizer, quiet = of(mode), np.zeros(4096, np.float32)
    noise = np.random.default_rng(0).normal(size=4096).astype(np.float32) * 0.2
    pictures = set()
    for turn in range(fps * 2):
        samples = kick() + noise if turn % fps < fps / 3 else noise * 0.1
        samples = np.roll(samples, turn * 101)  # sound never stands still
        frame = visualizer.draw(samples, 44100, 80, 14, 1 / fps)
        pictures.add(frame.chars.tobytes())
    assert (frame.chars != SPACE).sum() > 40 and len(pictures) >= 10
    for _ in range(fps * 6):
        frame = visualizer.draw(quiet, 44100, 80, 14, 1 / fps)
    for _ in range(fps):
        after = visualizer.draw(quiet, 44100, 80, 14, 1 / fps)
        assert (after.chars == frame.chars).all() and (after.colors == frame.colors).all()


@pytest.mark.parametrize("width", [2, 29, 30, 80, 81, 200])
def test_mirror_is_the_same_on_both_sides_with_bass_in_the_middle(width):
    mirror = of("mirror")
    for _ in range(10):
        frame = mirror.draw(tone(60), 44100, width, 12, DT)
    count, _ = Bars.layout(width)
    order = mirror._modes["mirror"]._order(count)
    assert (order == order[::-1]).all() and order.min() == 0
    assert (np.diff(order[: (count + 1) // 2]) == -1).all()
    if width >= 80:
        tall = np.flatnonzero((frame.chars == ord("#")).sum(axis=0) > 8)
        assert len(tall) and (abs(tall - width / 2) < width / 5).all()


def test_stars_fly_faster_with_bass():
    def travelled(samples):
        stars = of("stars")
        for _ in range(5):
            stars.draw(samples, 44100, 80, 20, DT)
        before = stars._modes["stars"]._stars[:, 2].copy()
        stars.draw(samples, 44100, 80, 20, DT)
        return np.median(before - stars._modes["stars"]._stars[:, 2])

    assert travelled(kick()) > 2 * travelled(tone(5000)) > 0
    assert travelled(np.zeros(4096, np.float32)) == 0


@pytest.mark.parametrize("mode", ["donut", "galaxy", "helix", "horizon", "train", "vinyl", "jellyfish"])
def test_the_music_moves_it_and_silence_does_not(mode):
    def changes(samples):
        visualizer, seen = of(mode), []
        for _ in range(30):
            seen.append(visualizer.draw(samples, 44100, 80, 20, DT).chars.tobytes())
        return len(set(seen))

    assert changes(np.zeros(4096, np.float32)) == 1
    assert changes(kick()) > 10


def test_the_donut_has_a_hole_and_stays_inside():
    for size in [(80, 14), (200, 40), (30, 20)]:
        donut = of("donut")
        donut._modes["donut"]._tilt = 0.0  # seen from the front
        solid = donut.draw(np.zeros(4096, np.float32), 44100, *size, DT).chars != SPACE
        width, height = size
        assert not solid[height // 2, width // 2] and solid.sum() > width * height / 12
        assert not solid[:, 0].any() and not solid[:, -1].any()


def test_the_fireworks_follow_the_hits():
    show, quiet = of("fireworks"), np.zeros(4096, np.float32)
    scene = show._modes["fireworks"]
    plan = {5: [Hit("beat", 0.8)], 20: [Hit("high", 0.5), Hit("low", 0.5)]}
    turn, sparks = 0, []
    scene._rhythm = SimpleNamespace(update=lambda *_: plan.get(turn, []))
    for turn in range(80):
        frame = show.draw(quiet, 44100, 80, 20, DT)
        sparks.append(len(scene._sparks))
        # The windows of the city flash with the beat.
        assert (frame.chars[-1] == ord("#")).any() == (5 <= turn < 10)
    assert sparks[4] == 0 and sparks[5] > sparks[20] - sparks[19] > 7 and sparks[-1] == 0


def on_beats(mode, beats):
    """A visualizer that hears a beat in these frames, whatever is played."""
    show = of(mode)
    turns = iter(range(10**6))
    show._modes[mode]._rhythm = SimpleNamespace(
        update=lambda *_: [Hit("beat", 0.8)] if next(turns) in beats else []
    )
    return show


@pytest.mark.parametrize("size, count", [((76, 20), 5), ((76, 7), 5), ((46, 12), 3), ((240, 60), 7)])
def test_the_cats_that_fit_are_there(size, count):
    frame = of("cats").draw(np.zeros(4096, np.float32), 44100, *size, DT)
    text = ["".join(map(chr, row)) for row in frame.chars]
    assert max(row.count("w") for row in text) == count  # mouths
    assert max(row.count("-   -") for row in text) == count  # asleep


def test_every_cat_sings_its_own_pitch_and_falls_asleep_without_it():
    visualizer = of("cats")
    cats = visualizer._modes["cats"]
    for hz, singer in ((60, 0), (9000, 4)):
        for turn in range(90):
            visualizer.draw(np.roll(tone(hz), turn * 101), 44100, 76, 20, DT)
        assert [mood == 3 for mood in cats._mood] == [cat == singer for cat in range(5)]
    asleep = []
    for _ in range(150):
        visualizer.draw(np.zeros(4096, np.float32), 44100, 76, 20, DT)
        asleep.append(cats._mood.count(0))
    assert asleep[0] < 5 and asleep[-1] == 5


def test_the_train_passes_hills_as_high_as_the_music():
    train = of("train")
    ride = train._modes["train"]
    for _ in range(150):
        train.draw(kick(), 44100, 60, 20, DT)
    loud = ride._near[-5:].mean()
    assert loud > 0.3 and ride._far[-5:].mean() < loud
    for _ in range(150):
        train.draw(np.zeros(4096, np.float32), 44100, 60, 20, DT)
    assert ride._speed == 0 and ride._near.max() > 0.3  # it stands among them


@pytest.mark.parametrize("size, wheels", [((110, 20), 5), ((76, 9), 3)])
def test_the_whole_train_is_there_in_every_size(size, wheels):
    frame = of("train").draw(np.zeros(4096, np.float32), 44100, *size, DT)
    lines = [row.tobytes().decode() for row in frame.chars]
    engine = lines[-2].partition(">")[0]  # the headlight shines beyond
    assert engine[-27 if wheels == 5 else -15 :].count("(|)") == wheels
    assert sum("____" in line for line in lines[-8:-2]) >= 2


def test_the_train_puffs_on_the_beat_and_does_not_flicker():
    show, quiet = on_beats("train", {5}), np.zeros(4096, np.float32)
    smoke = []
    for _ in range(100):
        show.draw(quiet, 44100, 80, 20, DT)
        smoke.append(len(show._modes["train"]._puffs))
    assert not any(smoke[:5]) and smoke[5] == 1 and smoke[-1] == 0
    train, before = of("train"), None
    for turn in range(90):  # a hard beat, twice a second
        frame = train.draw(kick() if turn % 15 < 4 else quiet, 44100, 80, 20, DT)
        if before is not None:
            assert (frame.chars != before).mean() < 0.15
        before = frame.chars


def test_cars_cross_the_city_on_the_beat_and_loud_houses_are_tall():
    show, quiet = on_beats("city", {5}), np.zeros(4096, np.float32)
    cars = []
    for _ in range(100):
        cars.append(b"o=o" in show.draw(quiet, 44100, 80, 20, DT).chars[-1].tobytes())
    assert not any(cars[:5]) and any(cars) and not cars[-1]

    def roofs(samples):
        city = of("city")
        for _ in range(20):
            frame = city.draw(samples, 44100, 80, 20, DT)
        return np.flatnonzero((frame.chars == ord("_")).any(axis=1)).min()

    assert roofs(tone(1000)) + 5 < roofs(quiet)


def test_the_record_keeps_what_was_played_and_stops_in_silence():
    show, quiet = of("vinyl"), np.zeros(4096, np.float32)
    record = show._modes["vinyl"]
    for _ in range(30):
        show.draw(tone(60), 44100, 80, 20, DT)
    cut = record._groove.max(axis=1)
    assert cut.argmax() < 6 and cut.max() > 0.8  # bass near the label
    for _ in range(150):
        show.draw(quiet, 44100, 80, 20, DT)
    assert record._speed == 0 and record._groove.max() > 0.8


def test_the_jellyfish_jumps_on_the_beat():
    show, quiet = on_beats("jellyfish", {5}), np.zeros(4096, np.float32)
    tops = []
    for _ in range(120):
        chars = show.draw(quiet, 44100, 60, 20, DT).chars
        tops.append(int(np.flatnonzero((chars == ord("~")).any(axis=1)).min()))
    assert min(tops[5:20]) < tops[0] == tops[-1]


def test_mountains_grow_with_the_music():
    def highest(samples):
        view = of("horizon")
        for _ in range(10):
            frame = view.draw(samples, 44100, 80, 20, DT)
        edge = np.isin(frame.chars[:12, :25], [ord(c) for c in "/_\\"])  # beside the sun
        return np.flatnonzero(edge.any(axis=1)).min()

    assert highest(tone(3000)) + 3 < highest(np.zeros(4096, np.float32))


# ----------------------------------------------------- what the engine shares


@pytest.fixture
def ramp(engine, tmp_path):
    path = tmp_path / "ramp.wav"
    sf.write(path, np.arange(44100 * 4) / (44100 * 4), 44100, subtype="FLOAT")
    engine.load(path)
    engine.play()
    return engine


def test_recent_is_what_was_played_before_volume(ramp):
    ramp.volume = 0.0
    ramp.pull(44100 * 2)  # enough to wrap around the ring
    expected = np.arange(44100 * 2 - 4096, 44100 * 2) / (44100 * 4)
    np.testing.assert_allclose(ramp.recent(4096), expected, atol=1e-6)


def test_recent_follows_the_sound_card_clock(ramp):
    """The picture shows what is audible now, not what was just handed over."""
    ramp.pull(44100)
    ramp._stream_rate = 44100
    block = ramp._tap_count
    ramp._tap_mark = (block, 10.0)  # the next block will be heard at t=10.0
    ramp.pull(512)
    fake = ramp._stream = SimpleNamespace(time=9.9, close=lambda: None, active=True)
    middle = ramp.recent(2048)[1024]  # t=9.9: 0.1 s before that block
    assert middle == pytest.approx((block - 4410) / (44100 * 4), abs=2e-5)
    fake.time = 20.0  # a clock that ran on without audio means the output died
    assert not ramp.recent(2048).any()


def test_pausing_empties_the_picture(ramp):
    ramp.pull(8192)
    assert ramp.recent(1024).any()
    ramp.pause()
    ramp.pull(8192)
    assert not ramp.recent(1024).any()
    assert len(ramp.recent(4096)) == 4096 and TAP_FRAMES >= 4096
