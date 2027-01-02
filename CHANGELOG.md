# Changelog

## Unreleased

## 0.1.25

**Catch replays minutes or hours apart.** FansCut now compares shots, sound
and subtitle wording across each finished file before a Plex update. It
groups overlapping matches and shows both times so you can check for a new
reply or an intentional flashback. The first check after updating runs again
even if you approved the old report. [Review a build](docs/timelines.md#check-for-repeated-scenes-before-plex)

## 0.1.24

**Pick a film from a TV collection in Community.** Open a shared repository,
search by title or episode code, or browse by season and viewing order. When
the editor offers opening and ending songs, you can switch editions before
you preview or build. FansCut adds only the film you choose. Existing cuts
stay in My cuts. [How to share a TV collection](docs/community.md#tv-collections)

## 0.1.23

**Check for repeated scenes before Plex updates.** With Plex connected, FansCut
now checks finished cuts for repeated shots, frozen pictures, repeated subtitle
lines and long pauses at source changes. Compare the marked timestamps
and approve the build or revise the cut. FansCut never trims a match for you.
Keep new builds outside folders that Plex scans independently until you are
ready to share them. [How to review a cut](docs/timelines.md#check-for-repeated-scenes-before-plex)

## 0.1.22

FansCut can show the chapters of a finished volume as individual Plex episodes.
The full volumes stay together in a separate season and playlist. Both views
read the same video files. In **Settings → All → Add to Plex**, you can check
which volumes support chapter playback and which files are missing.

**Cuts have their real title in Plex.** Plex showed the name of the file, like "Harbor Lights (II Low
Tide)". Newly added cuts show "Harbor Lights II: Low Tide", with the cut's tagline below it.
Older entries keep their metadata. Custom titles, sort titles and summaries stay in place.

**Plex looks for new files again.** After a build, and after you deleted a joined movie, FansCut asked
Plex to look, but Plex refused the way it asked. **Add to Plex** wasn't affected.

**An AI that makes a cut can now look for flashes.** A scene that ends a moment too late can show a
blink of the end credits before the next one. FansCut finds those before a build, and says where the
scene should end instead.

**Make all** on a cut's page now makes its other movies too, if they are no longer than an hour. A
cut in five short volumes no longer needs a visit to each one's page.

## 0.1.21

If you build FansCut from source, `npm ci` in `ui` now installs security fixes
for the tools that check and test the interface.

FansCut downloads less when you open it. Editors, settings and detail pages
load when you visit them. If the app fails to load, you can retry from the
same page.

The main menu stays in view on long pages. On short screens you can scroll
the menu on its own. On a phone, **Settings → All** keeps the current section
in a picker at the top, and the bottom menu leaves room for the Save button.

Trailers, songs and shorts show their creator’s artwork before you add them.
Their buttons sit beside their titles on phones. On wide screens, longer
lists of extras appear in columns.

## 0.1.20

Docker's `latest` now waits for the new downloads and their checksums to be
verified. Development builds get quicker checks, and the complete test suite
runs before a release enters `main`. Contributors can run `./dev.sh quick`
or `.\dev.ps1 quick` while working.

Ready-made joined movies now come from the community list,
like every other cut, so new ones appear without a new FansCut. FansCut keeps the ones it read last for
when you are offline. Movies you already made from them stay as they are.

The README now features three cuts with links to their recipes and to FansCut Community.

Picking a shared cut could answer "GitHub unreachable" when FansCut had been open for a while, and
worked on the second try. FansCut now makes that second try by itself.

## 0.1.19

**Plex gets the new version of a trailer, song or short.** When FansCut made one again, Plex kept the
old one, with the old scenes and without the new subtitles. FansCut now takes the old one out first,
and checks that Plex has read the new one. Where Plex still has an old one, FansCut replaces it by
itself.

## 0.1.18

**A cut shows what you get before you make it.** Its page plays the movie from your own films, scene
after scene, and says which film is on. Once the movie is made, the page plays that. Captions,
changed sound and effects are only in the finished movie, and the page says so.

**Trailers, songs and shorts have a poster of their own.** They all wore the poster of the movie they
came with. Now each one shows a scene from itself, unless its maker gave it a poster. **Another
scene** under the poster changes it with one click, and **Choose** takes a picture of yours. What is in
Plex already keeps the poster it has there.

**Trailers, songs and shorts keep their subtitles in Plex.** Plex reads no subtitle files next to
them, so FansCut puts the subtitles in the video there. It does that by itself for the ones it already
added, as long as the video it made is still where it was.

**Pages stand in the middle of a large screen.** On a 4K screen everything stood on the left.

**Pick an AI model from a list.** **Settings**, then **AI**, lists the models your keys, your Ollama and your
Claude Code or Codex login can use, with a search and a **Try it** button. There is one key per
provider, so the model that reads and the one that looks at pictures can come from different ones.
What you set up before keeps working. The address of a server of your own is under **A server of
your own**.

**The popcorn crowd is drawn live.** People move and throw popcorn when a movie is ready, and leave
sooner. A click anywhere or Escape sends them away. A movie that got ready while FansCut was closed
shows one line, and no crowd.

One film that can't be read, such as a broken download, no longer empties the **Ideas** page.

A cut made from the episodes of a show finds them in a plain folder, without Plex or Sonarr. Before,
its page said that all of them were missing. The page also says which show it needs, speaks of
episodes and not of films, and opens faster for a long show.

A plain folder of shows can have more kinds of file names. "Season 2" in a folder's name counts now,
so a season whose files start again at 01 is no longer hidden behind season 1, and "036 - Title" and
"Show 036 [1080p]" are read as well. When the numbers go on from one season's folder to the next, a
cut finds its episodes there too. Clips in an Extras folder don't take the place of an episode any
more.

Films in a plain folder don't need a folder each any more. FansCut finds the ones that lie loose, and
all of those in one folder, such as a trilogy, when their names have the year: "Harbor Lights
(2010).mkv" or "Harbor.Lights.2010.1080p.mkv". Before, it left out the loose ones and took a trilogy
for one film, so a cut said that films were missing. "Book 2" counts as season 2 of a show.

If your files have sound in several languages, you choose one next to the button that makes the
movie. Before, it took the first one, unless you knew the setting.

A cut can bring a second movie, such as the next part of a long story. That one has a page of its own
now, where you choose the sound, see how long it takes and whether it fits on the disk. Before, it was
a line in a list, and one press started hours of work. The list of episodes on a cut's page is less
than half as long.

When a cut brings songs, trailers or shorts, its page has one button that makes all of them. It says
how long that takes, starts with the shortest, and puts them in Plex under the cut.

A cut you added is known by its GitHub address with or without capital letters. Before, the same
address written the other way offered to add it a second time.

A trailer, song or short that goes under a cut in Plex isn't in the library a second time any more,
as a movie of its own. Ones that are there twice are put right after the update.

The size FansCut names before it makes a movie fits better. Small files, such as a show in HEVC,
grow when they are encoded again: a cut said 3 GB and came out at 7. The check for free disk space
goes by that size, so it could let a build start that didn't fit.

FansCut now needs Marcarr 0.3.9 and Prompture 1.19.4. On Windows, stopping an analysis in
Marcarr really stops ffmpeg when it was installed with Chocolatey or Scoop. If your Marcarr
runs on its own, update it too.

## 0.1.17

A movie you added to Plex yourself, by its folder, is known now: its page says that it's in Plex,
and its songs and trailers go under it.

A whole series joined into one movie starts and jumps faster when its files are on a server or NAS:
FansCut looks at 32 files at once now, not 8. With 62 episodes, a jump waited about a second for
that, and waits about a third of a second now.

A cut's page opens quickly while a movie is being made. When the films are on a server or NAS,
"Looking at your films" could take half a minute then, because FansCut asked for the same few files
hundreds of times. It asks once for each now.

**Scenes from a single film start where the cut says.** A cut that takes all its scenes from one film,
or from films in the same format, used to be copied without encoding it again. That is quick, but a copy
can't start at just any picture, so there were up to a few seconds of wrong pictures around each join.
Such a cut is encoded now, and every scene starts and ends on the right picture. That takes longer.
When it takes more than ten minutes, the build page also offers a **Quick copy**: done in minutes, with
scenes that can start a few seconds early.

A show without its openings and recaps is still copied, and its joins are clean now. A cut or a show
that you made before stays as it is until you build it again.

A cut with a caption can be shared in Community now.

## 0.1.16

**A cut can bring shorts, songs and a trailer.** The page of a cut from GitHub lists what else is in its
repository, and each one has a button of its own. You only make the ones you want. In Plex they
go under the movie you made from that cut: trailers with its trailers, songs and shorts with its
shorts. If that movie isn't in Plex yet, they wait and are added with it. A short tells one side of
the story, such as where somebody was while the movie looked elsewhere, and keeps surround sound.

**A cut file says what it is.** `"type"` is `movie`, `short`, `song` or `trailer`. A teaser is a trailer
now, and the ones you have keep working. The main cut of a repository stays `fanscut.json` and
names the others under `extras`. [How to add them](docs/community.md#shorts-songs-and-trailers-in-the-same-repository).

**Captions.** The title of a scene can be a caption now: large words low in the middle of the
picture, there at once, for a funny trailer or a short edit. Choose it in the editor under
**Title card**, then **Where**.

Scenes that are slowed down move smoothly now, they stuttered before.

The length on the page of a cut now counts scenes that are slowed down or held.

## 0.1.15

**Clearer pages.** Changes across the app, from a look at every page:

- A cut's page and its build page say so when the movie is made already, also when the job that
  made it is gone. Both then offer to build it again.
- **Health** starts with the files that are broken. Films that differ, languages, editions and
  better file names are folded away below, and the search looks through all of it. An old "can't
  be reached" goes away once that source answers.
- **New cut** has a search over your films.
- A show's seasons have a picture from their first episode. A season only shows **Canon only** and
  the other presets for a show with canon and filler. Audio without a language no longer says
  there is no English track.
- Joining films has one name everywhere. An idea for joined films offers **Join into one movie**
  first, and **Build one big file** says that it builds.
- The build page names your films in place of their codes, and fits on a phone.
- The advanced editor has the app's colours, and is one column on a phone.
- Two pages that ask for the same still at once both get it.

**FansCut says when there is a newer version.** The menu shows it, and **Settings**, then **About**
has the way to get it. FansCut asks GitHub once a day, sends nothing about you, and never updates by
itself. To turn it off: **Settings**, **All**, **Caches & network**, **New versions**.

The menu has a link to give FansCut a star on GitHub. FansCut also asks for one, once, after you get
your first cut.

**A cut can go on in a video editor.** On the page where you change a cut, **More** has **Save for a
video editor**. It saves a file that EffectCraft, DaVinci Resolve and Final Cut Pro open, with every
scene in its place, taken from your own films. Colour, titles, fades and transitions don't come along,
and FansCut says which ones your cut has.

**Open in EffectCraft.** If EffectCraft is on the computer FansCut runs on, **More** can open a cut, or
only some of its scenes, right in there, for titles and effects. FansCut cuts the scenes out of your
films first, so it opens at once, and every scene is a layer of its own. FansCut itself doesn't need it,
and without EffectCraft the button isn't there.

**Colour done by EffectCraft can't start on the wrong picture any more.** For some films the scene
could begin a little early.

A finished film with **Part 2** or **Part II** in its file name, such as `Tide.Pool.Part.2.mkv`,
was taken for an unfinished download. **Health** warned about it, and with a second copy next to it
the wrong file could be used.

New versions aren't sent to WinGet automatically for now. The Windows installer on the release page
is always the newest.

## 0.1.14

**Windows installs with WinGet.** FansCut submits each stable release to the WinGet
catalog for review. Once listed, it installs for your Windows account with
`winget install --exact --id jhd3197.FansCut`.

**A movie you have already isn't made again.** **Make this movie** now looks for a finished one
first: in the output folder, and next to what FansCut put in Plex. It finds it when the cut was
added a second time, when FansCut was set up anew, and when the file has another name. The page
then says so, and offers to put it in Plex, with the cut's own poster. **My cuts** calls it
**Built** too. To make it again anyway, for example in better quality, choose **Change the cut**
and build it there.

**A movie that doesn't fit isn't started.** FansCut now looks at the free space before it builds a
cut. If there is too little, it says how much the movie needs while it is made, how much is free
and on which disk. **Make this movie** says so before you press it, and offers the smaller 1080p
version if that one fits. A show without filler, openings and recaps is looked at in the same way,
and **Build cut** on the page of a season says so before you start.

Without the films, **Community** showed whole cuts last, below every teaser. They come first now,
with their poster and which films they need.

The Windows and Linux downloads have a fixed FFmpeg inside, 8.1, instead of the newest one of the
day. That is what broke builds in 0.1.7 to 0.1.11. The ones for macOS and Alpine keep FFmpeg 6.
Every download now builds two small cuts before a release goes out.

## 0.1.13

**FansCut looks different, and there is less of it.** The menu has five places: My cuts,
Community, Library, Activity (it was Jobs) and Settings. A new FansCut asks one thing first:
where your films are. It finds Plex, Radarr and Sonarr on your network by itself. After that it
shows what your films can make. Settings has the few things most people change, and **All
settings** has the rest.

**Every page starts the same way.** A page no longer repeats its name and explains itself when
the menu already says where you are. Pages that belong together are tabs at the top: **Cuts**,
**Join a series** (it was Virtual movies) and **Ideas** (it was Discover); **All**,
**Categories**, **Sets** and **Tags** in the library; **Jobs**, **Health** and **Logs** under
Activity. Buttons and lists look the same everywhere, there is much less to read, and what you
seldom need is under **More**.

**Make this movie.** The page of a community cut has one button. It adds the cut, lines it up
with your files, builds it and puts it in Plex. The page shows which parts of each film the cut
takes, how long it will need, and how much is left while it works. If a film is missing, it
says which one and which edition.

**The crowd.** People with popcorn come up when a movie starts being made, and cheer when one is
done. A movie that finished while FansCut was closed, or that your AI made, gets its cheer the
next time you open FansCut. They go away by themselves, and don't move if your computer is set
to show less motion.

**Library** has **Join films into one**: press the films in the order they should play.

**Community** shows whole cuts first, with a bigger poster and their GitHub stars, and teasers
below them as posters. What you don't have yet comes before what you have. Its search also takes
the GitHub address of a cut somebody sent you.

When GitHub doesn't answer while you add a cut, FansCut says so and tries again by itself.

A cut that was built right after it was added could stop with "run sync first". The build now
waits until the films are lined up.

**A cut's subtitles are ready much sooner.** FansCut read every film from start to end for them.
Most MKV files list where each subtitle line is, so it now reads only those. For a cut of three
long films on a network drive that took 10 minutes, and takes about one and a half now.

**Subtitle files next to a film count too.** A film that only has picture subtitles, as many
Blu-ray copies do, left its scenes in a cut without any. Put a text file next to the film, such
as `Harbor Lights.en.srt` or `Harbor Lights.en.forced.srt`, and FansCut uses it. It also no
longer splits one language in two when your films write its code differently.

## 0.1.12

**Make a cut with your AI agent.** FansCut now gives you a prompt to copy into Claude Code,
Codex or another agent on your computer. Choose what you want, such as a teaser, and which film
(from My cuts, a film's page or one of your cuts), and paste it. The agent looks through the
film, makes the cut and gives you a link to watch it. It asks before it builds or shares
anything. When you like the cut, it can put it on GitHub and offer it to the community list.
FansCut serves what the agent reads at `/agent.md`.

**Get the programs FansCut uses with a button.** Settings has a new section, Programs. It shows
whether FFmpeg, rclone and WinFsp are there, and gets one that is missing. Add to Plex has the
same buttons in place of commands to copy. Windows installs WinFsp, so it asks for your
permission. On macOS and Linux the button gets rclone, and FFmpeg has its command. One you
installed yourself always comes first.

**Cuts build with FFmpeg 9.** It dropped an option that FansCut used, so building a cut stopped
with "Unrecognized option 'filter_complex_script'". That was also so in the downloads for Windows
and Linux since at least 0.1.7, which have such an FFmpeg inside. FansCut now uses the option
that your FFmpeg has.

A film can be indexed **without Marcarr** now: FansCut finds its camera cuts, subtitle lines
and scenes itself. Tags, faces and the cast still need Marcarr.

`GET /api/timelines/{id}/broken-lines` lists the scenes of a cut that start or stop in the middle
of a line, which Arrange already showed.

Community cuts show their **GitHub stars**, which are the votes for them, and the cuts with
the most stars come first.

A cut without a poster, whose films have none here either, gets a **drawn poster** made from
one of the intermission scenes, with the cut's title on it. The scene fits the genre, and a cut
always keeps the same one. It used to be a few plain shapes.

The page of a show and the page of a film series show the real posters. They had a coloured
tile with the name on it, even when the posters were there.

**Add this cut** works without a GitHub token again. GitHub refused the question FansCut asked
it, with error 429. When GitHub doesn't answer, FansCut now says to wait a few minutes.

The page of a cut no longer says "about 1 MB" for a film smaller than 50 MB, such as a teaser.

**Teasers go under their film.** Add to Plex puts a teaser or trailer you built under its film
or show, as the film's trailer, and no longer in the library as a film of its own. For that
FansCut puts a copy in the film's folder, in `Trailers`; it never writes over a file of yours,
and the copy goes away with the cut. Teasers always have stereo sound in AAC now, which
browsers and chat apps can play. Where FansCut reads your films from a folder, it no longer
takes a trailer in there for the film.

**Building a cut is several times faster.** FansCut now makes a few parts of the film at the
same time and the sound next to them, lets an NVIDIA card make 4K pictures smaller itself, and
looks HDR colours up in a table where it used to work out each one. A 12-minute cut of three
4K HDR films in fast 1080p took between a third and a quarter of the time. The film looks the
same and its sound is the same. If the PC runs out of memory, it goes on with one part at a
time.

A fast 1080p build of an HDR film is no longer marked as HDR inside, which could make a TV
show it wrong. With ffmpeg 8 it also keeps the detail in the brightest places of films that
go above 1,000 nits, as it already did with ffmpeg 7.

In a big library the lists on Discover, My cuts and Virtual movies are ready sooner. With about
1,500 films, FansCut needs a sixth of a second for each, where it took up to a second.

**Films from a plain folder** are listed much sooner, above all when the folder is on another
computer: 1,360 films on a network drive took 47 seconds and take 6 now. Every time you save a
setting, FansCut reads the folder again. The first time it opens a show it measures every
episode, which took a minute for 66 episodes there and takes 16 seconds now. The community list
now also knows films from a folder by their title and year; it used to say you didn't have them,
unless the folder's name had an id in it. FansCut also reads the id where Jellyfin wants it, as
in `Harbor Lights (2010) [tmdbid-555]`, and leaves an IMDb id out of the film's title.

Sharing a long film no longer fails at the end with "The community can't be reached right now".
Reading the places where it is cut can take many minutes, and FansCut then sent it over a
connection that had been closed in the meantime.

**Someone else's cut fits your films much sooner.** FansCut looks for every scene again in your
own files. It now looks near the scene's time first, and reads three minutes around it only
when it isn't there. A cut with 166 scenes from three 4K films took 3 minutes, where it took 20
to 30. The scenes are also found at the right moment now, not a tenth of a second later: that
was put right afterwards for most copies, but not for one that runs faster or has parts cut out.
While it looks, FansCut no longer checks in the background which film series can be joined, which
made it take half as long again on a new install. It also no longer asks you to check a place
that is right: a cut that ends in silence, like the end of the credits, was found a few seconds
too early, because silence sounds the same everywhere.

Sharing or exporting a cut takes about two thirds of the time, because FansCut reads the
picture at each place once, where it did so twice. With the NVIDIA card turned on for building,
it takes about a fifth.

**A virtual movie keeps playing when one of its films is replaced.** When Radarr swaps a film
for a better file, FansCut now prepares the movie again by itself, as it did for shows. It looks
every ten minutes, so it is usually done before anyone presses play, and Plex gets the new
version. A film whose start or end you picked by hand, and whose new file has another length, is
left for you: it would be cut in the wrong place.

A cut's page no longer says "Not in your library" about films FansCut has found in a plain
films folder. It knew them for the build, but not on that page, so the preview didn't play.

The GitHub page says what FansCut makes and what you need for it. `AGENTS.md` tells an AI agent
how to help you with it, so you can give it the link and ask.

## 0.1.11

The page of a community cut shows the cut's own poster and the films it is made from, each
with whether you have it. It says when a cut needs an Extended version and your file's name
doesn't tell which one it is. **Add this cut** puts it in My cuts, where you see it before you
build it. A cut you have already added opens from there, with **Get the new version** when its
maker changed it. A FansCut without any films asks where they are, where it used to say that you
own none of them.

The poster a cut comes with is now shown on the cut and in My cuts too, and it is one of the
choices under **New poster**. Before, only the built film had it.

Posters are there at once. A poster that only Plex has was fetched while you looked at the
page, a few at a time, so tiles stayed empty for seconds. FansCut now gets them ahead of time,
starting when it starts, and makes the covers of your categories then too.

A cut or a playlist without a poster of its own shows the posters of its films in My cuts and
on its page, like on Discover, instead of a drawing. A category's cover has all of its films
again: the ones whose poster came from Radarr were left out.

**End titles.** A scene's title can now stand on black: the picture fades out and the words
come up large in the middle, while the music goes on. In the full editor choose **End, on
black** under the title. The small title in the corner stays as it was, except in HDR films,
where it was as bright as the TV can go and is now a normal white.

A scene cut can be shared as a **teaser**. The community list and its page say so, and you
find them all by searching for "teaser".

Clearing a title in the full editor no longer keeps the cut from being saved.

The films in a virtual movie can get a better picture. Turn on what they need: clean up,
sharper, or HDR colours. You see an example first, then one button makes a copy of every
film on your graphics card, and the movie plays those once all of them are made. The
films' own files stay as they are. The steps are done by Real-ESRGAN or by NVIDIA's own
effects for RTX cards; FansCut downloads them when you press the button.
See `docs/virtual-movies.md`.

Ready-made and shared movies now join at the exact frame in other releases of the films
too. A film's start or end could be up to five frames off there, so a bit of the wrong shot
showed at a join; a film could even start a few seconds early for it.

Where a scene ends on black, **Sync** no longer moves the cut two frames too early.

A virtual movie whose first film starts partway in always has a time for its first picture.
In some files it had none, and ffmpeg warned about it when it copied the movie.

While FansCut makes the copies a virtual movie needs, its tile says **Getting ready**. It
said the films don't fit together, in red, as if **Add to Plex** had failed. One that could
not be made says so, instead of getting ready forever.

Discover offers a film series once, as a merged movie. It had a second card, **Story
order**, that played the same films in the same order. That card is now only there for
series whose story runs in another order than the films came out, and it follows the story.
A playlist of any other series is one press away on the series' own page: **Play in order**.

## 0.1.10

The first page now gets a new FansCut going. The ready-made movies you have the films for
are on it, each with **Add to Plex**. If Plex still needs something for that, such as a
program for the drive, the page says what and how; before, the button was just missing. A
FansCut without any films asks where they are.

**Add all to Plex** puts every ready-made movie you have all of in your Plex with one
button, on the first page and under Virtual movies. The ones that need no converted copies
go first, and the page shows how far they are and what went wrong with one that failed.

A new FansCut connects to the Plex, Radarr and Sonarr on its computer by itself. That was
meant to work already, but the downloads and `fanscut serve` skipped it. One that is set up
is not changed, and `FANSCUT_AUTODETECT=0` turns it off.

**Add to Plex** now works on Linux when Plex has a user of its own, which is the usual way
to install it. The page says so first and has the command that lets Plex in. Where the
home folder is closed to other users, as on Ubuntu, the drive goes in `/var/tmp`; until
now Plex could not reach it whatever you did. After a crash of the drive on Linux or macOS
it comes back by itself, and on a Mac FansCut finds rclone when you open it with a double-click.

The ready-made movie of a show is also offered when your shows come from a plain folder,
without TVDB ids in the names.

The Build page says how much time your NVIDIA graphics card would save, and turns it on
with one click. FansCut tries the card first, so the offer only shows on a PC where it
works. For a long 4K cut it can be the difference between a day and a few hours. Health
now tests the card too; before, it only looked for the encoder's name, which most ffmpeg
builds have on any PC.

Write notes on a cut and on single scenes, for example why a scene starts later. They are
saved in the cut file as `notes` and `note`. You write them in **Arrange**, and the cut's
page shows them, with the name of each scene. See `docs/timelines.md`.

Changing only a cut's words, such as its title or a note, no longer throws away the matched
cut points.

**Scenes over a sound** in the full editor: pick a song or a speech from where to where,
then lay other scenes over it, like a music video or a trailer. The sound stays whole
whatever you do to the scenes, and **Play it** plays it all before you build. See
`docs/timelines.md`.

A sound that goes on over a cut no longer drops for a few thousandths of a second at the
cut. Build a cut again to get it.

In the full editor you can jump to any moment of the preview, and the length of a scene
counts its speed and the last frame it holds.

A long cut that you change is built again much sooner. Only the parts that changed are
encoded; the others are copied out of the film from before, without losing quality. This
works for films built from this version on.

A blend between two films no longer fails with "can't convert negative int to unsigned".
It did for some files, mostly ones that ffmpeg wrote with AAC sound, and then the whole
joined movie could not be saved.

A cut made from another release finds its places in files with holes in their sound. Those
moved everything after a hole, so a film could end seconds too early, and FansCut was sure
of it. Finding intros and credits was off in the same files.

Subtitles of a cut follow what you hear. A line borrowed from another scene had no
subtitle, or the one of the scene you see. A line that starts before its picture, or runs
on after it, was cut short. A line whose start was cut away could show for up to a second
with nothing said; it is left out now. Build a cut again to get them.

On a busy PC a changed cut could be encoded from the start again without a word, because
ffmpeg took too long to say its version. FansCut waits longer now. It also keeps trying to
delete its work files when Windows still holds one.

**Sync** lines a cut up to the exact frame, in every copy that only starts earlier or later.
It was up to a tenth of a second off, even in the release a cut was made from, so a scene
could end on a flash of the next shot. Sound borrowed from another scene now moves with its
film. A copy that starts later is also found by its picture alone, as when its first sound
track is a dub.

A cut can leave out the names of its films. FansCut fills in the ones it knows, and a cut of
films called "Took" is saved as "Took", not "Took timeline".

## 0.1.9

**Build and add to Plex** on a cut's page does both in one step: the film goes into Plex
when it is done, hours later if need be. FansCut first checks that Plex can open the
folder, so it doesn't find that out after the build. **Only build** is next to it.

FansCut starts on Windows from the Start menu, from the installer's **Start
FansCut** and from `FansCut.bat`. In 0.1.8 they stopped with a usage error, because
they give no command. `fanscut` without a command is now the same as `fanscut serve`.
Choose **Install for me only** in the installer: installed for all users, FansCut can't
write its settings and doesn't start. See `docs/install.md`.

On a Mac, films you build with the app go to the `FansCut/output` folder in your home
folder. The app had no folder it could write them to.

**Add to Plex** on a cut you built works the first time too. It said Plex can't open the
folder, because a film's own folder has only files in it.

Cuts that are encoded again keep their surround sound. It used to become stereo, and the
bass channel was lost. Now it is 5.1 in AC-3, which TVs and receivers play as it is. Build
a cut again to get it; stereo films stay stereo.

Subtitles of a long cut are ready much sooner: each film is read once for all its
languages, not once for each. A film that takes too long to read no longer fails a build
that is otherwise done; the build says which film has no subtitles.

The time a fast build of 4K films takes is no longer guessed three times too short.

## 0.1.8

A cut you built goes into Plex with one button, **Add to Plex** on its page, in
the same library as the virtual movies. Only the film's own folder goes in, and it
plays without FansCut running. Build it again and Plex gets the new file by itself.
The page says a cut is in Plex only when it is. See `docs/timelines.md`.

Long cuts that jump around in several 4K films render instead of running out of
memory. The picture is made in pieces, and all the sound at the end.

The three cuts that come with FansCut have names of their own now: Thaw plays the
61 episodes of a show as one film, Stag eight films with intermissions, and Hike
three films straight on. They know what they play by its TMDB or TVDB id, and the
Virtual movies page says which of your films or shows that is. For a show that is
only a folder, put its id in the folder's name, like `{tvdb-555}`. Movies you
already made from them stay as they are.

A cut finds its films in a plain folder of films too, by title and year, without
Plex or Radarr. A cut without fingerprints no longer lists all its cut points as
unchecked.

FansCut is getting a community for sharing what you make, without an account: only
the places where the films are cut leave your computer. The share page and the
Community page are in this version. The server they talk to is not running yet, and
until it is, FansCut doesn't ask. See `docs/community.md`.

## 0.1.7

Virtual movies play several films as one, with a short intermission between
them and nothing rendered or copied. The new Virtual movies page finds the film
series in your library and joins them; a collection's page can too. You pick
where each film's credits start from its own frames; a film without a picked
point plays in full. Covers are collages of the films' own posters. **Add to
Plex** does the rest with one button: a drive with the movies (it needs rclone,
and WinFsp on Windows), one Plex library for all of them, and the cover. Jellyfin
and VLC play a direct address. Fifty drawn intermissions name the film that comes
next, and a poster editor with seven designs makes the cover, or upload your own.
See `docs/virtual-movies.md`.

A show can be a virtual movie too, with its seasons played as one file. FansCut
suggests where each episode's story starts and ends, and leaves out the openings
and credits once you accept them. Where two episodes meet it makes a short clip,
so the story goes on without the fade to white or black: a blend or a cut, with
the music ringing out over the next scene. The Joins page plays them all and lets
you change each one. An episode in another size or format no longer stops a show:
FansCut makes a copy of it that fits, and the original stays. A virtual movie can
be saved as a cut file and made again from someone else's files.

A cut in the first or last 4 seconds of a file is now found where it is when a
timeline is synced; it used to be up to 4 seconds off.

Categories are FansCut's own film lists, 56 of them, from Magic to Heists, made
from Wikidata. Switch one on and it is kept as a collection in Plex
and a box set in Jellyfin, with a poster, and updated every night. Make your own
too. FansCut never touches a collection it did not make. See
`docs/categories.md`.

FansCut now needs Marcarr 0.3.7, which finds camera cuts in dark scenes, no
longer tags light through a window as snow, and tags the rest of a scene when an
older tag covers only part of it.

Three cuts come with FansCut: a show of 61 episodes as one film, eight films with
intermissions, and three films played straight on. The Virtual movies page shows
the ones your library has, and **Add to Plex** makes one from your own files. When
some of them don't fit the others, such as two episodes at another frame rate, that
one button makes their copies too. The page says first how much room these take.

MP4 films can be in a virtual movie, with each other and with MKVs, and nothing
is copied for them either. FansCut reads where everything is from the MP4's own
index, so they are ready faster than MKVs.

A film series whose films don't all fit together gets a button on the Virtual
movies page too. It says how much room the copies take, then makes them, joins
all the films and adds the movie to Plex in one go. Films at 23.98 and 24 frames a
second need no copy.

A folder that only holds a film's sample no longer counts as having the film.

Films whose sound is in different formats can be one virtual movie, also when it
is AAC in stereo in one and in 5.1 in another. FansCut makes the track a film
lacks from its own sound, and plays it next to the untouched file: about 1 GB for
a four-hour 4K film. A cut file now finds the version of a film it was made for,
when you have both the extended one and the one from cinemas.

Films with and without Dolby Vision can be one virtual movie. It plays in HDR10,
which all of them have; only a movie whose films all have the same Dolby Vision
keeps it.

On Windows, cancelling a render now stops ffmpeg and removes its part file when
ffmpeg was installed with Chocolatey. That puts a small launcher on the PATH, and
only the launcher was stopped while the real ffmpeg went on working. Time limits
on ffmpeg work there now too, and ffmpeg ends when FansCut does.

Re-encoded cuts keep picture and sound together however many segments they
have. Segment times that fall between frames used to add a fraction of a frame
of drift at each cut (up to half a second over 60 cuts in a test); every join
now stays within one frame of its planned time. Crossfades and dissolves no
longer lose sound when the next scene comes from earlier in the same file, and
a dissolve can follow a plain cut. A render already in the cache is not redone.

## 0.1.6

Season cuts now use the same episode numbering as the episode table. Series
exports honor the preferred audio language. Choosing Keep on a cached export
protects it from automatic cleanup, including every part of a timeline.

Changing the container, layout, output directory, variant or selected audio
track now produces the requested export. Empty timelines stop before writing
metadata. FansCut marks a Plex collection update complete only after Plex
accepts it. Changing Marcarr settings cancels obsolete registration retries.

A series fan cut now gets the same finish as a timeline render: a Plex-style
folder (`output/Title - fan cut/`), `poster.jpg`, a `.nfo`, and a Plex
collection add when Plex is set up. The file is still named
`Title - fan cut.<hash>.mkv`. Settings → Output has a layout option;
`render.series_layout: flat` keeps the older single-file path.

Built-in cut templates are data-driven schema-1 JSON under
`fanscut/templates/builtins/v1/`, including a themed supercut type with
`tag_rules` (Winter edition is one). New cut (`/new`) previews what the cut
will contain and an estimated length. Discover has a Community cuts gallery
for fanscut-community index entries, with kind badges, sources, repo info,
and an empty state when the catalogue has no cuts yet. An exported
`fanscut.json` from a timeline cut validates as a schema-2 community recipe.

Scenes and Library Tags can filter and sort by `found_by` and status, so a
leftover false Christmas tag (for example one found by look) is easy to
reject. Rejected moments stay hidden unless you ask for them.

`POST /api/scenes/to-timeline` can build a themed cut from several tags
(`tags_any` or `tags_all`), with optional `found_by`, `min_segment` /
`max_segment`, and accepted-only scenes by default, ordered by source time.
The single `tag` parameter still works. Find has an Any/All toggle so a
search can be Christmas or snow. The built-in Winter edition template
(`winter-edition`) is that cut of the films you pick.

FansCut now depends on Marcarr `>=0.3.6,<0.4` (the lock pins
`marcarr==0.3.6`) and `@marcarr/settings-kit` 0.1.5. The release workflow is
pinned to `release-reusable.yml@v0.3.6`. Marcarr 0.3.6 includes the
occasion-cue fixes ([#77](https://github.com/jhd3197/marcarr/pull/77)), so a
running Marcarr 0.3.6 no longer tags snow as Christmas or bats and pumpkin
patches as Halloween. `docs/tags-v1.json` already matches that catalog, and
a tag read back can carry `found_by`. About uses the kit's Uptime row
instead of putting uptime in the Version hint. Kit toggles, buttons and
dialogs use FansCut Sky (`#00AEEF`) through `--kit-accent`, not Marcarr
yellow.

Settings uses `@marcarr/settings-kit` 0.1.5: the shared `AboutPanel` (Version,
optional Uptime, Updates, Data folder, Logs, Links / Support),
`UnsavedChangesDialog` instead of `window.confirm`, Cancel on secret fields,
`secretForTest` for connection tests, `relatedKey` and `aria-label`s,
env-locked Marcarr fields, and PathField Test on media folders. Programmatic
`navigate()` is guarded with `wrapNavigate`.

The Docker/runtime lock (`requirements.lock`) now pins `marcarr==0.3.6`.
The release workflow is pinned to Marcarr `v0.3.6`. Pushes to `dev` still
publish only the GHCR `:dev` image (plus `:{next}.devN` and `sha-<full SHA>`).
A `workflow_dispatch` dry run can set `simulate_dev_push` to exercise that
docker-only path from a branch (image built, not pushed). `FANSCUT_DATA_DIR`
overrides `paths.data_dir` so the v0.3.4 standalone smoke test (and the
packaged launchers) can point the data folder at a throwaway directory. A `vX.Y.Z` tag on
`main` still publishes the GitHub release, standalone assets, and GHCR tags
`latest` / `<version>` / `sha-<full SHA>`. Backend, frontend and Chromium
checks run before publication.

0.1.3 of the kit (Clear on secrets, Test on URL fields, the unsaved-changes
guard, separate Backup and About, and generic connection-test errors) and the
`v0.3.3` pipeline pin shipped on `dev` / `main` ahead of this cut.

## 0.1.5 and earlier

Notes for 0.1.0 through 0.1.5 are on the
[GitHub releases](https://github.com/jhd3197/FansCut/releases) page. Those
versions were numbered by the previous pipeline and were not written back into
`fanscut/__init__.py`.
