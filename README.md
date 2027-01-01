# asciiamp

**A free terminal music player and visualizer for Windows, drawn in plain text.** Seventeen ASCII
scenes move to the beat of your own songs, or of whatever you play in Spotify, YouTube
Music and other apps.

![asciiamp playing demo songs in four color themes: a cherry tree in bloom under the moon, a choir of cats, a lofi girl with headphones and a steam train at night](demo.gif)

**[Download for Windows](../../releases/latest)**: one file, no installation, no Python.
On your phone: [asciiamp for Android](https://github.com/zgf43/asciiamp-android).

- **Seventeen visualizers**: a choir of cats, a lofi girl who nods to the beat, a train,
  jellyfish, falling cherry blossom, a spinning record, a night city and [more](#the-visualizer)
- **Works with Spotify and other apps** too, with the
  [separate visualizer](#the-visualizer-for-other-apps): nothing to connect, no sign-in
- **Lyrics** that follow the song
- **Playlists**, search, media keys, and a shuffle that keeps songs by one artist apart
- **Even loudness**, so that you don't have to reach for the volume
- **Ten color themes**, and every color can be your own
- **Plain ASCII or high detail**: [your choice](#high-detail), with pictures made
  of tiny dots and a soft glow around everything bright
- **Song search and download** with yt-dlp, without leaving the player
- **No ads, no accounts, no tracking**, and all the code is here

The same player in [high detail](#high-detail), where everything bright glows, new in
1.7.0. Press `c` to turn it on:

![asciiamp in high detail, glowing softly in four color themes: a steam train under the moon, a jellyfish, a choir of cats and bars](high-detail.gif)

If you like it, a star helps other people find it.

> [!IMPORTANT]
> **To download songs in the app, install ffmpeg first.** The app gets yt-dlp by
> itself, but yt-dlp cannot make the song files without ffmpeg. YouTube also needs
> Deno. Run these in PowerShell:
>
> ```powershell
> winget install Gyan.FFmpeg
> winget install DenoLand.Deno
> ```
>
> **Then restart your PC** if the app still says that ffmpeg is needed. Playing your
> own music needs none of this.

Plays **MP3, FLAC, OGG, Opus and WAV**. It cannot read M4A, AAC, WebM or WMA;
such files are left out and counted in a message.

## The app

Download `asciiamp.exe` from the [latest release](../../releases/latest) and
double-click it. It is a single file for Windows 10/11 that needs no Python, so
you can copy it anywhere. The first time it asks for your music folder; after
that it opens the same folder again. Press `o` to choose another one.

Listening in Spotify, YouTube Music or another app? `asciiamp-visualizer.exe`, from
the same page, is [the visualizer on its own](#the-visualizer-for-other-apps).

## Is it safe? Windows warned me

asciiamp is not a virus. Windows may still warn you, or your antivirus may even
call it possible malware, because `asciiamp.exe` is **not signed**: it has no paid
certificate that tells Windows who made it. Small free programs often get such
warnings. You do not have to take my word for it:

- **Read the code.** All of it is on this page.
- **Check your download.** Every [release](../../releases) lists the SHA-256
  checksum of its file. Compare it with what this prints:
  `Get-FileHash .\asciiamp.exe`
- **Scan it yourself.** Drop the file on [VirusTotal](https://www.virustotal.com),
  which checks it with about 70 virus scanners. I encourage you to do this with every
  version. I will not post scans of each new version any more: every one is a new file
  to the scanners, and reporting the false alarms to Microsoft each time is tedious.
  When you read the result, keep in mind that the program is not signed, so a few
  scanners may flag it.
- **See the last scans I posted**, of version 1.2.0, from 30 December 2026:
  - The player, `asciiamp.exe`: 3 of 70 scanners flagged it
    ([report](https://www.virustotal.com/gui/file/c525baae12b8359493715d1d7220600d0473963664b93a58cafbeacb1fa45df3)).
  - `asciiamp-visualizer.exe`: 2 of 61 scanners flagged it
    ([report](https://www.virustotal.com/gui/file/0ab201cfdeeae9356813cb2c3b212ed99dde8775e6055f2285e886fdfadcfc18)).

  Bkav Pro and SecureAge flagged both, with only a general label. Microsoft
  flagged the player, but not the visualizer, as `Trojan:Win32/Wacatac.B!ml`. That
  sounds serious, but the `!ml` means that it is a guess by machine learning, not a
  known virus. It gave version 1.1.0 another label, `Program:Win32/Wacapew.C!ml`.
  I believe these are false alarms: the apps are new, unsigned and packed into
  one file that unpacks itself when it starts, which some scanners distrust.
  Windows may still block the player because of it.
- **Build it yourself**, as described below, and never use my file at all.

It goes online only for the lyrics, downloads and [update check](#updating) described
below. It has no ads,
no accounts and no tracking.

If you see "Windows protected your PC" and are happy with the file, choose **More
info**, then **Run anyway**.

## Build the app yourself

You need Windows 10/11, [Git](https://git-scm.com) and
[Python](https://www.python.org) 3.12 or newer. In PowerShell, in a folder with a
short path, run:

```powershell
git clone https://github.com/zgf43/asciiamp
cd asciiamp
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
.\build.cmd
```

Your own apps are then `dist\asciiamp.exe` and `dist\asciiamp-visualizer.exe`.
Their checksums differ from those of the release, because every build comes out
slightly different.

## Run it with Python instead

Made for Windows 10/11 with Windows Terminal and Python 3.12 or newer
(developed and tested on Python 3.14). In this folder, run:

```powershell
python -m venv "$env:USERPROFILE\.venvs\asciiamp"
& "$env:USERPROFILE\.venvs\asciiamp\Scripts\python.exe" -m pip install -r requirements.txt
```

`play.cmd` looks for a `.venv` in this folder first, then for that one. The
second place exists because Windows cannot install the libraries when the
folder's own path is very long.

Then start it:

```powershell
.\play.cmd "C:\path\to\music"
```

Subfolders are included. Without a folder it behaves like the app. No music at hand? This writes a few short tunes, and
some deliberately broken files, to `demo_music`:

```powershell
& "$env:USERPROFILE\.venvs\asciiamp\Scripts\python.exe" tools\make_demo_music.py
```

## Keys

| Key | Action |
|---|---|
| `Space` | play / pause |
| `n` / `p` | next / previous (`p` restarts the track after 3 seconds) |
| `Left` / `Right` | seek 5 seconds |
| `+` / `-` on the numpad | volume |
| `s` | shuffle on / off |
| `r` | repeat: off, all, one |
| `v` | next visualizer; there are seventeen |
| `l` | lyrics on / off |
| `,` / `.` | show the lyrics half a second earlier / later |
| `e` | even loudness on / off |
| media keys | play, pause and skip, in any window |
| `Up` / `Down`, `PgUp` / `PgDn`, `Home` / `End` | move through the list |
| `Enter` | play the selected track |
| `/` | search title, artist, album and filename; accents do not matter |
| `Esc` | leave search and show everything |
| `d` | download a song from the internet |
| `Delete` | delete the selected song (asks first); in a playlist, only take it off the list |
| `m` | playlists: open, make, rename or delete one |
| `a` | add the selected song to a playlist |
| `Shift` + `Up` / `Down` | move the selected song in a playlist |
| `c` | customize colors and layout |
| `o` | open another music folder |
| `u` | update the app |
| `?` | help |
| `q` | quit |

While the search box is active, letters go into the box. `Enter` plays the
match and gives the keys back to the player.

## Updating

This works the same in the player and in the [visualizer for other
apps](#the-visualizer-for-other-apps). When a new version is out, the app says so at the bottom of the window. Press `u`, then
`y`: it downloads the new version, closes, and starts again; the player goes on with the same song. If you
do nothing, you keep the version you have.

- The app asks GitHub for the newest version each time it starts. Nothing about you or
  your music is sent, and nothing is downloaded until you press `y`.
- The new file is used only if it matches the checksum of the release and runs on your
  PC. Otherwise your version stays.
- This came with version 1.3.0 of the player and 1.5.0 of the visualizer. From an older
  one, download the app once more by hand.
- Each app updates only itself. If you run them with Python, they do not.

## Carrying on

The player starts with the song and the spot where you left it, in the same
playlist and with the same volume, shuffle, repeat and lyrics settings. A shuffled round also goes on, so
songs you have already heard do not come back early. The place is saved every few
seconds, so closing the window is fine.

## Media keys

Play, pause and skip on the keyboard or headphones also work while you use
another program. Windows sends them to the player that was used last, and shows
the song in its volume popup.

## Even loudness

Every song is measured once, in the background, and then plays about as loud as
the others (-14 LUFS, like the big streaming services). Until a new song has been
measured its loudness is a guess that is corrected gently. `e` turns this off and
on. The files are not changed.

## Lyrics

Press `l`. In a wide window the lyrics appear beside the songs, in a narrow one in
place of the visualizer. The line being sung is highlighted.

- They come from [LRCLIB](https://lrclib.net), a free collection made by its
  users, so some songs have none and mistakes happen. The title and artist are
  sent there, only while the lyrics are shown. Found lyrics are kept.
- `not timed` means that the times are unknown or made for a version of another
  length; the text then scrolls along at an even pace.
- If the lines come too late or too early, press `,` or `.`. This is remembered
  for each song.
- A `.lrc` file with the same name next to the song is used first.

## Customizing

Press `c`. The player stays visible and shows every change at once.

- `Up` / `Down` picks a row, `Left` / `Right` changes it. Clicking a value works
  too. `Esc` closes the window; everything is remembered for next time.
- **Theme**: green, ocean, purple, candy, sunset, amber, fire, neon, mono, and
  paper, which is light.
- **Colors**: each of the 11 colors can be changed on its own. `Enter` lets you
  type one, such as `orange`, `light blue` or `#ff8800`; `Delete` brings back
  the original. Your colors stay with the theme you made them in, so trying
  another theme does not lose them. `Delete` on the theme row removes them.
- **Characters** and **detail**: plain ASCII, or [high detail](#high-detail).
- **Layout**: which visualizer is shown, or none; its size; what the bars are
  made of; the style of the frames; the banner on or off. The banner and the
  visualizer still make way when the window is too small for them.

## High detail

asciiamp starts in plain ASCII. Two rows in the customize window (`c`) change that, in
the player and in the visualizer for other apps:

| Row | Choice | What you get |
|---|---|---|
| characters | `ascii` | plain text only |
| | `unicode` | every picture drawn with tiny dots or real symbols, thin lines, solid bars and round frames |
| detail | `classic` | plain colors |
| | `high` | light: everything bright glows softly on what is around it, and colors fade |

- `high` turns `unicode` on by itself. Going back to `ascii` makes everything plain
  again, also the bars and the frames. Song titles always keep their own letters.
- In `unicode`, waveform, stars, donut, horizon, galaxy, helix, fireworks, vinyl and
  jellyfish are made of tiny dots, up to 8 times finer. Train, city, sakura, lanterns,
  lofi and cats mix dots for moons, hills and blossom with lines, round corners and
  symbols. Bars and mirror get solid blocks.
- With `high`, the moon lights up the sky, lanterns warm the night and bars shine, each
  in its own color. The light changes slowly and never flashes.
- **Empty boxes instead of dots?** Your terminal has no font with these characters.
  Use Windows Terminal, whose usual fonts (Cascadia Mono and Cascadia Code) have all
  of them, or set the characters back to `ascii`.
- It needs a little more of your processor. The heaviest picture, the jellyfish, took
  about 9% of one core instead of 7% when I measured it. The terminal itself took 1 to 3%.

## Shuffle

Press `s`. Every song plays once before any song comes back, also when you pick
songs yourself in between. Songs of the same artist are kept apart where that is
possible. With repeat set to all, each round gets a new order, and the songs you
heard last do not come back early in the next one.

## Playlists

Select a song and press `a` to add it to a playlist, or to start a new one. The list
you used last is already selected, so `a` and `Enter` add the next song.

Press `m` to see your playlists and `Enter` to open one. The song list then shows only
its songs, and playing, shuffle, repeat and search stay inside it. A song that is in
the playlist plays on when you open it. **All songs**, at the top, brings everything
back.

- In a playlist, `Shift` + `Up` / `Down` moves the selected song, and `Delete` takes
  it off the list. The file stays on your PC.
- In the `m` window, `n` makes a playlist, `r` renames one and `Delete` deletes one.
  Its songs stay too.
- A playlist remembers where its songs are. Songs that are not in the folder you have
  open are left out and counted; they are back when you open their folder. If you move
  or rename a file, add it again.

## Deleting songs

Select a song in the list of all songs and press `Delete`. The player asks first: `y` moves the file to
the Windows Recycle Bin, `n` or `Esc` keeps it. To get a song back, restore it
from the Recycle Bin and start the player again.

If the song is playing, the next one starts. Where Windows has no Recycle Bin,
such as USB sticks and network drives, the player refuses and keeps the file.

## Downloading songs

This needs ffmpeg, and Deno for YouTube; see [the top of this page](#asciiamp).

Press `d`, type a song name or paste a link, and press `Enter` to search. Pick a
result with `Up` / `Down` and press `Enter` again to download it. You can queue
several, close the window with `Esc` and keep listening: new songs appear at the
end of the list, and in their alphabetical place the next time you start.

- Names search YouTube. Links work for any site yt-dlp supports, one song at a
  time; playlists and live streams are refused.
- Songs are saved as Opus in the folder that is open. If the song you pick is
  marked `have it`, it is already there.
- The player keeps its own yt-dlp in `%LOCALAPPDATA%\asciiamp`. It is fetched
  from the official releases on first use (about 20 MB) and checked for updates
  once a day when you search. Your own yt-dlp and its settings are not used.
- Quitting stops a running download and removes the unfinished file.

Only download music you are allowed to save; YouTube's terms restrict it.

## The visualizer

- **Bars**: log-spaced bands from 40 Hz to 16 kHz. They rise fast and fall
  smoothly; the small markers show recent peaks.
- **Waveform**: 0.03 seconds of the sound itself, held steady.
- **Mirror**: bars with the bass in the middle and the treble at both sides.
- **Stars**: a flight through space that speeds up with the bass.
- **Donut**: turns in 3D, faster with the bass, and bulges where it is loud.
- **Horizon**: a drive towards the sun, between mountains made of the music.
- **Galaxy**: a turning spiral. Bass lights up the core, treble the outer arms.
- **Helix**: a turning double helix, wide where the music is loud.
- **Fireworks**: a big one for every beat, smaller ones for the drums in between
  and sparkles for the cymbals. It takes a few seconds to learn the tempo of a
  song; until then it follows the drums alone.
- **Train**: a ride through the night. The song draws the hills: the bass those
  close by, the treble those far away. Every window is a pitch, and the engine
  puffs on the beat. A larger picture gets a larger train.
- **City**: a skyline at night. Every building is a pitch: the louder, the taller
  and the more windows are lit. Cars drive by on the beat.
- **Vinyl**: a record with the music in its grooves, bass near the label. The arm
  nods with the beat.
- **Jellyfish**: they swim with the beat, glow when it is loud, and every tentacle
  waves to its own pitch.
- **Sakura**: a cherry tree in bloom under the moon. Every beat shakes petals
  loose, and they drift past a stone lantern and a shrine gate and settle on the ground.
- **Lanterns**: paper lanterns rise over a mountain lake. One leaves on every beat,
  and each glows with its own pitch.
- **Lofi**: a girl with headphones nods to the beat by her window, while the city
  outside plays the pitches. The cat does not care.
- **Cats**: a choir on a fence. Every cat has its own pitch, bass on the left: it sleeps,
  listens, hums or sings, and the tails swing with the beat. A wider picture gets more cats.

`v` goes through them in this order. The customize window (`c`) also has them,
and going left there goes back one.

It ignores the volume setting and adjusts itself to quiet and loud songs.

## The visualizer for other apps

![A girl with headphones, drawn in text, nods by her window while a cat sleeps](visualizer.gif)

`asciiamp-visualizer.exe` is the visualizer on its own, in a window of its own. It
follows whatever this computer plays: Spotify, YouTube Music in a browser, a game.
Start the music, then start it. There is nothing to connect and no sign-in.

| Key | Action |
|---|---|
| `v`, `Space` or `Right` / `Left` | next / previous visualizer |
| `,` / `.` | show the picture earlier / later, for sound that comes late |
| `c` | customize; it keeps its own look, apart from the player |
| `u` | [update](#updating) the visualizer |
| `q` or `Esc` | quit |

- It hears everything together, so other sounds, such as notifications, show too.
- It listens to the sound output, never to the microphone. The sound is only used
  for the picture: it is not saved or sent anywhere.
- The song is shown if the app shares it with Windows.
- It learns the tempo within a few seconds, and then draws every beat slightly
  ahead of time, so that you see it when you hear it.
- Bluetooth headphones play the sound late. Press `.` until the picture fits; this
  is remembered for each sound output.
- Apps that take over the sound card completely ("exclusive mode") are not heard.

With Python, start it with `python -m asciiamp.standalone`.

## Good to know

- **Missing tags**: artist and title are taken from the filename
  (`Artist - Title [video id].opus`). The player
  never changes your files; it only removes a song when you delete it.
- **Broken files** are marked in red and skipped. In damaged files the player
  jumps over the bad part if it can; some badly damaged MP3 and Opus files
  still end early.
- **Unplugged or changed sound output**: playback moves to the new Windows
  default output. If there is none, it pauses; `Space` tries again.
- **The remembered folder, place and look** are stored in
  `%APPDATA%\asciiamp\settings.json`, playlists in `playlists.json` beside it;
  loudness and lyrics in
  `%LOCALAPPDATA%\asciiamp`.
- **Large folders** open at once. Tags are read in the background, so for a
  while search only finds what is in the filenames.
- **No colors?** Check that the environment variable `NO_COLOR` is not set.

## How it works

| File | Job |
|---|---|
| `asciiamp/engine.py` | decodes ahead in one thread, feeds the sound card from another |
| `asciiamp/devices.py` | asks Windows for the default sound output |
| `asciiamp/folders.py` | the folder window, and remembering the folder |
| `asciiamp/settings.py` | the file with everything that is remembered |
| `asciiamp/look.py` | themes, own colors and layout choices |
| `asciiamp/playlists.py` | the file with the playlists |
| `asciiamp/loudness.py` | measures songs, so that all play equally loud |
| `asciiamp/mediakeys.py` | the media controls of Windows |
| `asciiamp/lyrics.py` | finds lyrics and the line being sung |
| `asciiamp/recycle.py` | moves deleted songs to the Recycle Bin |
| `asciiamp/com.py` | helper to call Windows |
| `asciiamp/downloads.py` | searches and downloads with yt-dlp, and keeps it up to date |
| `asciiamp/updates.py` | finds a new version of the app and puts it in place |
| `asciiamp/process.py` | runs yt-dlp so that it can always be stopped |
| `asciiamp/player.py` | playlist order, shuffle, repeat, skipping broken files |
| `asciiamp/library.py` | finds files, reads tags, search text |
| `asciiamp/visualizer.py` | FFT and the seventeen pictures; no interface code |
| `asciiamp/rhythm.py` | hears drum hits, finds the tempo and knows when a beat is due |
| `asciiamp/listener.py` | hears what the computer plays |
| `asciiamp/standalone.py` | the visualizer for other apps |
| `asciiamp/panels.py` | the parts of the main screen |
| `asciiamp/windows.py` | the help, delete, download, update, playlist and customize windows |
| `asciiamp/ui.py` | the app itself: puts those together and handles the keys |

The sound card callback only copies ready-made samples: no disk access and no
locks. The visualizer uses the sound card's clock to pick the samples that are
audible right now, not the ones that were just queued.

## Tests

```powershell
$py = "$env:USERPROFILE\.venvs\asciiamp\Scripts\python.exe"
& $py -m pip install -r requirements-dev.txt
& $py -m pytest
```

Two more checks, both silent:

```powershell
& $py tools\stress_playback.py demo_music   # dropouts on the real sound card
& $py tools\check_library.py "C:\path\to\music"   # does every song open and seek?
```

## License

[GPL-3.0](LICENSE): you may use, change and share asciiamp. If you share a changed
version, its source code must be available under the same license.
