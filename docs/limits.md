# Limits

- Output has the first video and first audio track of each file
  (`render.language` picks a preferred audio language). Extra audio tracks and
  subtitles are not carried over. Timeline renders are the exception for text
  subtitles, which follow the cut as Plex sidecars (see
  [Timeline cuts](timelines.md#edit-operations)).
- Stream copy needs all files to match (codec, size, frame rate, audio format);
  otherwise FansCut re-encodes, which is slower. Cuts happen between
  episodes, so mixed sources mean a re-encode. A [timeline cut](timelines.md) is always
  re-encoded, unless it only joins whole files: its scenes have to start on the right picture.
- Virtual movies join MKV and MP4 files with the same picture size (black bars aside).
  FansCut can convert the ones that differ, but not HDR, and makes missing sound (see
  [Virtual movies](virtual-movies.md#what-fits-together)).
- Better copies in a virtual movie need a graphics card and a tool that FansCut doesn't
  come with. Clean up and HDR colours work only on Windows with an NVIDIA RTX card. Films
  that are HDR already can't have them, and films larger than 1080p can't be drawn sharper.
- HDR films in a virtual movie follow each other as they are: no intermissions,
  blends or cuts. The better copies FansCut makes in HDR can have them.
- [Categories](categories.md) find a film by its TMDB id, so films that Plex or
  Jellyfin has not matched are left out.
- No accounts. Set `server.auth: api_key` to make every API call (and the UI)
  ask for the API key; `server.viewer_key` adds a read-only key. Don't expose
  it to the internet without a reverse proxy in front. See
  [Security](security.md).
- One worker, one job at a time.
- Plex support is lighter-tested than Sonarr and folder mode.
- Filler labels depend on a third-party dataset and on matching the right
  catalogue entry. Check the match, especially for shows with several seasons
  in one catalogue entry.
