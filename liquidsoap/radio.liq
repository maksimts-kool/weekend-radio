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

api_url  = environment.get(default="http://api:8080", "API_URL")
token    = environment.get(default="", "INTERNAL_TOKEN")
ice_host = environment.get(default="icecast", "ICECAST_HOST")
ice_port = int_of_string(environment.get(default="8000", "ICECAST_PORT"))
ice_pass = environment.get(default="hackme", "ICECAST_SOURCE_PASSWORD")
mount    = environment.get(default="radio.mp3", "ICECAST_MOUNT")
station  = environment.get(default="SBA Weekend Radio", "STATION_NAME")

show = request.queue(id="show")

# Tell the API which timeline item just started (it drives "now playing" + WebSocket).
def notify(m) =
  if m["wr_show"] != "" then
    j = json()
    j.add("show", m["wr_show"])
    j.add("index", m["wr_index"])
    j.add("cue_in", m["liq_cue_in"])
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
show.on_track(synchronous=false, notify)

radio = crossfade(duration=2.0, show)

output.icecast(
  %mp3(bitrate=192, samplerate=44100, stereo=true),
  host=ice_host, port=ice_port, password=ice_pass, mount=mount,
  name=station, description="Friday, Saturday & Sunday", genre="Various",
  fallible=true,
  radio
)
