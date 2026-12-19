# SBA Weekend Radio – Liquidsoap automation.
#
# The API pushes every item of a show (songs + announcements) into the "show" request
# queue over telnet. Liquidsoap plays them back to back with short crossfades, sends the
# result to Icecast and tells the API whenever a new item starts. When the queue runs
# empty the output stops, so the Icecast mount only exists while a show is on air.

settings.server.telnet := true
settings.server.telnet.bind_addr := "0.0.0.0"
settings.server.telnet.port := 1234
settings.log.stdout := true
settings.log.file := false
settings.log.level := 3
# All cached music and announcements are 48 kHz Opus: run the whole pipeline at 48 kHz so nothing
# is resampled to 44.1 kHz in real time (a source of tiny glitches on small machines).
settings.frame.audio.samplerate := 48000

api_url  = environment.get(default="http://api:8080", "API_URL")
token    = environment.get(default="", "INTERNAL_TOKEN")
ice_host = environment.get(default="icecast", "ICECAST_HOST")
ice_port = int_of_string(environment.get(default="8000", "ICECAST_PORT"))
ice_pass = environment.get(default="hackme", "ICECAST_SOURCE_PASSWORD")
mount    = environment.get(default="radio.mp3", "ICECAST_MOUNT")
station  = environment.get(default="SBA Weekend Radio", "STATION_NAME")

# prefetch=2: the next two items are prepared ahead of time, never at the last second.
show     = request.queue(id="show", prefetch=2)
# Listener song requests: played before the next show item, at the next track boundary.
requests = request.queue(id="requests", prefetch=2)
live     = fallback(id="live", track_sensitive=true, [requests, show])

# Tell the API which item just started (it drives "now playing" + WebSocket).
# Show items carry wr_show/wr_index, listener requests carry wr_request.
def notify(m) =
  if m["wr_show"] != "" or m["wr_request"] != "" then
    j = json()
    j.add("show", m["wr_show"])
    j.add("index", m["wr_index"])
    j.add("cue_in", m["liq_cue_in"])
    j.add("request_id", m["wr_request"])
    try
      ignore(http.post(
        headers=[("Content-Type", "application/json"), ("X-Token", token)],
        data=json.stringify(j),
        "#{api_url}/api/internal/track"
      ))
    catch err do
      log.important("Could not notify the API: #{err}")
    end
  end
end
live.on_track(synchronous=false, notify)

radio = crossfade(duration=2.0, live)

output.icecast(
  %mp3(bitrate=192, samplerate=48000, stereo=true),
  host=ice_host, port=ice_port, password=ice_pass, mount=mount,
  name=station, description="Friday, Saturday & Sunday", genre="Various",
  fallible=true,
  radio
)
