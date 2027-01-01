# Changelog

Changes to the Blue Iris integration, newest first. Each release lists any **breaking changes** first: what changed, who
is affected and what to do.

## Unreleased

### Breaking changes

- **Home Assistant 2026.8.0 or later is now required.** The integration has needed it since its September 2026 update, which
  links each camera to its Blue Iris server with a Home Assistant feature added in 2026.8.0. On older versions the
  camera and sensor entities fail to load, with "unexpected keyword argument 'via_device_id'" in the log. HACS now
  shows the right minimum.
  - **Who is affected:** installs on Home Assistant 2026.7 or earlier.
  - **What to do:** update Home Assistant to 2026.8.0 or later before updating this integration. Nothing else changes:
    your entities, settings and automations stay as they are.

- **Three entity attributes are removed because they exposed your Blue Iris login session.** Home Assistant records
  entity attributes in its history and shows them to every user, and anyone holding the session could use Blue Iris
  with this integration's rights. Removed:
  - `snapshot_url` on each **Last Motion Event** sensor (a Blue Iris image URL carrying the session),
  - `last_snapshot_url` on each **camera** entity (the same URL),
  - `session_id` on the **Connection Health** sensor.

  Nothing else changes: the sensors' states and their other attributes (`event_type`, `last_detection`, `memo`,
  `labels`, `matched_labels`, `stored_path`, `camera_id`), and both snapshot services with every field they return
  (`snapshot_url`, `local_snapshot_url`, `saved_path`, …), work as before. The "Blue Iris - Last Motion Event
  Notifications" blueprints (Companion App and Telegram) are not affected.
  - **Who is affected:** automations, scripts or dashboards that read one of the three attributes.
  - **What to do:** take the image from the integration's snapshot service or from the camera through Home Assistant.

    Before:

    ```yaml
    image: "{{ state_attr('sensor.front_door_last_motion_event', 'snapshot_url') }}"
    ```

    After, the event's alert image, saved to Home Assistant's local media (protected by Home Assistant's login):

    ```yaml
    - action: blueiris.latest_motion_event_snapshot
      data:
        entity_id: camera.front_door
      response_variable: bi_snapshot
    - action: notify.mobile_app_my_phone
      data:
        message: Motion at the front door
        data:
          image: "{{ bi_snapshot.snapshot_url }}?v={{ now().timestamp() }}"
    ```

    Or the current image, saved the same way: `blueiris.current_camera_snapshot` with the same `entity_id`; it
    returns `snapshot_url`, `local_snapshot_url` and `saved_path` too. For Telegram, send the file:
    `file: "{{ bi_snapshot.saved_path }}"`.

    Or, without saving a file, the camera through Home Assistant's camera proxy, which the Companion App loads with your
    Home Assistant login:

    ```yaml
    image: /api/camera_proxy/camera.front_door
    ```

    `session_id` has no replacement: nothing outside the integration should use the Blue Iris session.

- **The `trigger_camera` and `move_to_preset` actions now fail when Blue Iris doesn't carry them out.** Before, a
  refused or unanswered command was only written to the debug log, and the action reported success. Now the action
  stops with an error naming each camera that failed and why (for a group, each member). Every camera is still tried,
  and each only once, also when a group and one of its cameras are both named. If one of the named entities is not a
  Blue Iris camera, or is a camera Blue Iris no longer reports, the action is refused before anything is sent.
  - **Who is affected:** automations and scripts that call these actions and expect them never to fail.
  - **What to do:** nothing, if you want to know when a camera didn't trigger or move. To keep an automation running
    past a failed camera, add `continue_on_error: true` to that step:

    ```yaml
    - action: blueiris.trigger_camera
      continue_on_error: true
      data:
        entity_id: camera.front_door
    ```

- **A command is no longer repeated when Blue Iris doesn't answer.** Triggering a camera, moving to a PTZ preset,
  changing the profile or schedule, and installing a Blue Iris update were sent up to three times when a reply was slow
  or lost, so a camera could be triggered three times by one action. Each is now sent once. When no reply comes, you
  see, for example, "Blue Iris did not confirm the trigger, so it may or may not have happened. Check Blue Iris before
  trying again." When the profile changed but holding it was not confirmed, the message says exactly that, and the
  profile select shows the new profile. If Blue Iris refuses a command because its login had expired (after a Blue Iris restart, for example), the
  integration logs in again and sends it once more, as before: Blue Iris did not carry it out.
  - **Who is affected:** anyone whose Blue Iris answers slowly (more than 10 seconds) or over an unreliable network.
  - **What to do:** when you see the message, check Blue Iris (the camera, the profile) before repeating the action.

  The same trigger or preset sent to a camera while the first is still unanswered (at most 10 seconds) isn't sent a second
  time: both actions get the one answer.

- **A profile or schedule change that Blue Iris doesn't show is now an error.** It was reported as done when Blue Iris
  accepted the request, even when Blue Iris then still showed the old profile or schedule. Now the integration looks at the
  answer and, if the change isn't in it, reads Blue Iris's status once more. If the change isn't there either, you see "Blue
  Iris did not confirm the change to …". When Blue Iris doesn't report which profile is active and Hold Profile Changes is
  off, nothing is sent and the error says so.
  - **Who is affected:** automations that change the profile or schedule, when Blue Iris doesn't follow.
  - **What to do:** check in Blue Iris why the change doesn't take effect. To keep an automation running past it, add
    `continue_on_error: true` to that step.

- **An address that redirects no longer works.** The integration followed a redirect, for example from `http` to `https` by a
  proxy, and with it could repeat a command or send your login session to another address. It now stops, and says "The Blue
  Iris address answers with a redirect to another address".
  - **Who is affected:** installs whose Blue Iris host and port answer with a redirect, usually a reverse proxy.
  - **What to do:** choose **Reconfigure** on the integration's page and enter the address the redirect leads to: for a move
    to HTTPS, turn SSL on and set the HTTPS port.

- **The camera actions follow Home Assistant's permissions.** `trigger_camera`, `move_to_preset`,
  `latest_motion_event_snapshot` and `current_camera_snapshot` now refuse a Home Assistant user who may not control the
  camera (for a group, each camera the action would reach), as Home Assistant's own camera actions do. Before, a user who may
  only look could trigger and move cameras.
  - **Who is affected:** Home Assistant users in the read-only group or with permissions of their own. Administrators,
    ordinary users and automations are not.
  - **What to do:** give the user control of those cameras, or start the action from an automation. A script doesn't help:
    Home Assistant runs it with the rights of the user who starts it.

- **The Connection Health sensor now says when the connection fails, and why.** It became "unavailable" whenever an update
  failed, so it never said what was wrong. It now shows Healthy or Unhealthy; automations and templates see `connected` and
  `unhealthy`. Only when Home Assistant starts, or the integration is reloaded, while Blue Iris is away is it still "unavailable",
  like all of the integration, until Blue Iris answers. While it is unhealthy, its new attribute `reason` is `server_unreachable`,
  `auth_failed`, `server_error`, `unreadable_reply` or `reconnecting` (the README says what each means), and `last_error` holds
  the error itself.
  - **Who is affected:** automations that watch Connection Health for `unavailable`, and those that run at any change of the
    sensor, without a `to:` or `from:`: its attributes count the failed updates, so it changes at each one. Those that check
    for `connected` work as before.
  - **What to do:** trigger on the change to `unhealthy` (`to: unhealthy`), and use the attribute `reason` if only one cause matters to you, for
    example `{{ state_attr('sensor.blue_iris_server_connection_health', 'reason') == 'auth_failed' }}`.

- **The schedules the integration offers are now saved by name.** They were saved by their position in Blue Iris's
  schedule list, so adding, removing or reordering schedules in Blue Iris silently changed which ones the schedule
  select offered.
  - **Who is affected:** installs that limited the schedule select to some schedules.
  - **What to do:** usually nothing. At the first connection after updating, your saved choices are converted to the
    names Blue Iris reports at that moment. If a choice can't be matched (for example, if you changed your schedules
    since you picked them), it is left out instead of offering every schedule, and Home Assistant shows "Check the Blue
    Iris schedule selection". Open the integration's Options, choose the schedules again and save.

- **Selecting the profile Blue Iris is already in no longer holds it when Hold Profile Changes is off.** Blue Iris sets
  another profile temporarily, but holds the profile that is already active when it is sent, also when Blue Iris's
  schedule chose it. So selecting the active profile (from an automation, from the select while the schedule had
  already switched to it, or twice in quick succession) quietly held it, and the schedule stopped changing profiles.
  The integration now reads what Blue Iris holds first, and sends nothing when the profile is already active.
  - **Who is affected:** installs with **Hold Profile Changes** off whose automations select the profile already in
    force in order to hold it.
  - **What to do:** usually nothing. To hold profiles you select, turn on the **Hold Profile Changes** switch on the
    Blue Iris server device; selecting a profile then holds it, including the one already in force.

- **Entities no longer carry an `icon` attribute.** Their icons now come from Home Assistant's icon translations
  (`icons.json`), so the dashboards show the same icons, but the entity state no longer includes `icon`.
  - **Who is affected:** only templates or automations that read an entity's `icon` attribute (for example
    `state_attr('select.blueiris_profile', 'icon')`).
  - **What to do:** use the icon you want directly in the template or card; icons you set yourself on an entity
    (Settings → Entities) are not affected.

- **The Log level option is removed; use Home Assistant's own debug logging.** On the Blue Iris integration's page,
  choose **Enable debug logging**, reproduce the problem, then **Disable debug logging** to download the log. The
  option set the integration's log level again at every reload, which could also switch off debug logging you had
  turned on in Home Assistant.
  - **Who is affected:** installs that set Log level to something other than Default.
  - **What to do:** nothing for troubleshooting (use the menu above). To keep a level permanently, add it to
    `configuration.yaml` and restart Home Assistant:

    ```yaml
    logger:
      logs:
        custom_components.blueiris: debug   # or info, warning, error
    ```

    The old setting is removed when the integration starts.

- **The Uptime sensor now shows when Blue Iris started, as a date and time, instead of a number of hours.** Home
  Assistant shows it as "3 days ago" and so on, and its history gets a new row only when Blue Iris restarts, not at
  every update. The sensor keeps its entity ID (the examples below use `sensor.blue_iris_server_uptime`; use yours).
  - **Who is affected:** templates, automations and cards that read the number (for example
    `states('sensor.blue_iris_server_uptime') | int`). Earlier history stays as numbers.
  - **What to do:** to get the hours Blue Iris has been running, as the sensor showed them, use
    `(now() - states('sensor.blue_iris_server_uptime') | as_datetime).total_seconds() / 3600`. If you had chosen another
    unit for the sensor, leave out `/ 3600` for seconds, or divide by 60 for minutes or by 86400 for days.

- **The `blueiris.reload` action is removed; Home Assistant's own action does the same.**
  - **Who is affected:** automations, scripts and dashboards that call `blueiris.reload`: the call now fails, saying the
    action isn't found. Reloading "All YAML configuration" in Home Assistant's developer tools called it too, so that
    no longer reloads Blue Iris.
  - **What to do:** call `homeassistant.reload_config_entry` instead. In the automation editor, choose **Reload config
    entry** and pick the Blue Iris entry. In YAML, name any entity of the integration (yours may be called differently):

    ```yaml
    - action: homeassistant.reload_config_entry
      data:
        entry_id: "{{ config_entry_id('sensor.blue_iris_server_connection_health') }}"
    ```

    With more than one Blue Iris server, call it once for each. To reload by hand, use **Reload** in the menu (⋮) on the
    integration's page.

- **`move_to_preset` moves only the cameras Blue Iris says have PTZ.** For a group (or an area, device, floor or
  label), the PTZ cameras in it move and the others are left out; the action is refused when none of them has PTZ. A
  camera entity named directly that Blue Iris says has no PTZ refuses the action, naming it, and nothing is sent.
  Before, every camera in the target was sent the preset.
  - **Who is affected:** automations that name a camera without PTZ in the action's entities: they are now refused. So is a
    preset that isn't a whole number, such as `2.5`, which moved the camera to preset 2.
  - **What to do:** remove those cameras from the action's entities, and use a whole number from 1 to 40. Nothing changes
    for groups, areas and devices, apart from the cameras without PTZ no longer being sent the preset.

- **An MQTT message with `"trigger": "OFF"` now ends Motion, Audio, DIO and External of its camera together.** Blue Iris sends
  one when nothing triggers the camera any more, and it may name only the latest of its triggers, so the others stayed on.
  Before, it ended only the sensor its `type` named.
  - **Who is affected:** setups that publish such a message themselves, for example an automation that resets a sensor that
    stayed on: it now also ends motion that is still going on. Blue Iris's own On Reset action, as `docs/bi-manual.md` shows
    it, needs no change. A message of the type `Connectivity` still changes only that sensor.
  - **What to do:** remove such an automation; the sensors no longer stay on.

### Added

- **The README names the supported Blue Iris version:** Blue Iris 6, checked on 6.1.9.4. Nothing changes in the
  integration; earlier versions are not tested.

- **A Shield switch on the Blue Iris server device** (when the integration's Blue Iris user is an admin). It shows and
  sets Blue Iris's global Shield: on arms Blue Iris's alerts, off disarms them (Blue Iris shows "Disarmed"), handy
  for alarm-style automations. Blue Iris's yellow Shield (arming after a delay, also its state at start-up) shows as
  on. A change shows as done only when Blue Iris confirms it.
- **A Memory Usage sensor** (diagnostic): how full the memory of Blue Iris's computer is, in percent, as Blue Iris
  reports it, from the status the integration already reads.

- **Reconfigure can change the server's address.** Host, port, SSL and Verify SSL can now be changed along with the
  username and password, so a Blue Iris PC with a new IP address or a move to HTTPS no longer means deleting the
  integration and choosing every option again. The new details are checked first, and an address that reaches a
  different Blue Iris server is refused, by its Server Name in Blue Iris; so is one that reports no Server Name, since it
  can't be compared. When nothing changed and the integration works, nothing is reloaded. Entities, devices and Options stay as they are.

- **A repair notice when MQTT is missing.** If any motion, audio, connectivity, DIO or external sensor is selected but
  Home Assistant's MQTT integration isn't set up, Home Assistant shows "Blue Iris sensors need MQTT", since those
  sensors would never change. It goes away once MQTT is set up or the sensors are deselected.
- **Camera entities follow Blue Iris's connection messages.** A camera becomes available again as soon as Blue Iris
  reports it connected over MQTT (before, only at the next camera list read, up to 10 minutes later), and unavailable
  as soon as it reports the connection lost. Without MQTT, or for camera groups, it follows the camera list as before.

- **A Resume Schedule button on the Blue Iris server device** (when the integration's Blue Iris user is an admin).
  After a profile change from Home Assistant holds a profile (Hold Profile Changes on) or sets it temporarily, it
  hands profile changes back to Blue Iris's schedule. Pressing it while the schedule already runs does nothing.
- **A CPU Usage sensor** (diagnostic) with the CPU use Blue Iris reports for its computer, from the status the
  integration already reads.

- **A Motion Event entity for each camera with motion sensing.** It records an event each time Blue Iris reports
  motion, typed `motion`, `motion_person`, `motion_vehicle`, `motion_animal` or `motion_multi` from your AI Label
  Mapping, with the labels as event data. Automations can trigger on a kind of detection from the UI, and detections
  show in the logbook. The Last Motion Event sensor stays as it is.

- **The camera actions take devices, areas, floors and labels.** `trigger_camera`, `move_to_preset`,
  `latest_motion_event_snapshot` and `current_camera_snapshot` accept any Home Assistant target, not only camera
  entities, so "trigger every camera in the Garden area" works. Only Blue Iris cameras in the target are used; a
  target with none is refused, and the snapshot actions still need exactly one camera. Naming camera entities works
  as before.

- **Re-authentication.** When Blue Iris rejects the stored username or password (for example after you change it in
  Blue Iris), the integration stops retrying and Home Assistant shows "Authentication expired for" your server
  under Repairs, and a **Reconfigure** button on the integration's page. Enter the credentials Blue Iris accepts now; they are checked before they are saved, and your entities and settings stay as
  they are. Expired sessions, Blue Iris restarts, network interruptions, timeouts and server errors never trigger this:
  they recover by themselves. Reconfigure still works as before.

### Fixed

- **Motion is no longer missed or stuck when Blue Iris names several triggers in one message.** When a camera that sees motion
  is also triggered by an automation, a group or a sound, Blue Iris names all of it (`External,Motion,Zone A`). The integration
  read nothing of such a message: the detection was missing, with its Motion Event and any notification, and Motion, External
  and Alerts could stay on for hours. Now each named source turns its own sensor on, and the end of the trigger turns off all
  of them.
  - What the camera itself detects (`ONVIF`) or Blue Iris's object tracker (`AI`) counts as motion, also without motion beside
    it. Such alerts were ignored ([issue 49](https://github.com/kramttocs/ha-blueiris/issues/49)).
  - Motion that starts while something else has already triggered the camera is reported only with two settings in Blue Iris:
    see the tip under "Cameras" in [docs/bi-manual.md](https://github.com/kramttocs/ha-blueiris/blob/main/docs/bi-manual.md).
- With debug logging on, the log also names an MQTT message that changes no sensor, with its type, and each command sent to
  Blue Iris, with what it asks for.
- The profile and schedule selects follow Blue Iris. Profiles and schedules you add, rename or remove there show within 6
  hours, or after Blue Iris restarts (before, only after the integration was reloaded). The selects, the Hold Profile
  Changes and Shield switches and the Resume Schedule button are unavailable while the integration's Blue Iris user has no
  admin rights. Two profiles whose labels would read the same always get their number in front.
- A camera removed from Blue Iris becomes unavailable, with its sensors, instead of keeping its last state, at the
  next read of the camera list.
- Saving the Options changes only what the form shows. A saved camera, profile or schedule that Blue Iris doesn't list at that
  moment is kept, and works again when Blue Iris lists it again (after a reload, if it was missing at the start); before, saving dropped it. Hold Profile Changes keeps
  the value its switch has, and the AI Label Mapping stays when no Motion Sensors are selected.
- Two profiles with the same name have their number in front in the setup and Options forms too, as in the select, and two
  cameras with the same name have their Blue Iris short name behind it.
- A snapshot that can't be fetched or saved, on a full disk for example, leaves the previous picture as it was, and the action
  says what went wrong. With `create_public_copy`, both pictures are written before either takes the old one's place; if the public one is refused
  only then, the private one is new and the public one old, and the message names the one that wasn't saved. An empty
  answer from Blue Iris no longer replaces a picture. The links it returns are written so that a file name with a space or a `#` works.
- Two snapshots of one camera asked for shortly after each other are taken in turn, so the older picture can't end up in the
  newer one's place.
- After the system name is changed in Blue Iris, the cameras' sensors keep their states. Before, Connectivity read unknown until the next
  camera list.
- Motion reaches Last Motion Event and the camera's attributes also when the MQTT topic writes the camera's short name in other letters
  (upper or lower case), as it already reached the Motion sensor.
- The latest motion event snapshot returns, and adds the picture to, the motion event that was the latest one when the
  action started, also when another one arrives while the picture is fetched.
- Every motion message from Blue Iris is an event of its own. Two that arrived within 0.3 seconds counted as one.
- The status is shown as soon as Blue Iris sends it, without waiting for a camera list read in the same update. A slow, older
  answer no longer puts back a profile, schedule or Shield you have just changed.
- One value Blue Iris sends in an unexpected form makes that value unknown, instead of failing the whole update or showing
  something wrong. A CPU or memory use outside 0 to 100 % is unknown too.
- Reloading or deleting the integration while Blue Iris is being asked something ends quietly: nothing more is sent, and a
  command still waiting for its answer is reported as not confirmed.
- Errors shown by the integration's actions and controls say in plain words what went wrong (Blue Iris could not be reached,
  its reply could not be read, the address redirects to another one), and name a camera by its name in Blue Iris. When Blue Iris takes a
  profile but refuses to hold it, the message says so, with Blue Iris's reason.
- Your Blue Iris login session is removed from everything Blue Iris sends before the integration logs it, shows it or
  puts it in the diagnostics.
- Live streams use the current Blue Iris login session, also just after it was renewed.
- Setting up the integration says what is wrong when Blue Iris's camera list can't be read, instead of one message for every
  cause.
- Home Assistant 2026.12 no longer logs that the integration uses a device description in a way that stops working in Home
  Assistant 2027.12.
- When only the camera list can't be read, the integration keeps the cameras it knows and tries again 25 seconds later. Before,
  everything became unavailable until the list came, the profile, Shield and CPU included.
- The Audio Sensors option lists only cameras that have audio in Blue Iris. A camera without audio could be chosen there, and
  got no sensor.
- `consecutive_failures` on Connection Health counts each update that fails, but not one that is interrupted before Blue Iris
  answers. It stayed at 1 until the reason changed.
- The server's device shows the new Blue Iris version after an update, without a reload of the integration.
- The README's Motion Event example no longer misses a detection that arrives while Blue Iris's web server is away. Its two
  notification examples are gone: they sent nothing in that case, and could send the last detection again afterwards. If you
  copied one, use the blueprint the README recommends.
- Blue Iris is read every 25 seconds also while its MQTT messages keep arriving. Each message started the wait again, so
  on a busy camera the profile, schedule and other server details could stay out of date for as long as messages came
  less than 25 seconds apart.
- An MQTT message no longer makes Connection Health read `connected`, and cameras available, while Blue Iris's web server
  can't be reached. Motion and the other MQTT sensors still work during such an outage, as before.
- A Blue Iris that accepts connections but doesn't answer in time is reported once, like one that can't be reached, not as
  an error in the log at every attempt.
- Downloaded diagnostics show when the last update succeeded (it was always empty).
- Camera entities show Blue Iris's camera details in their attributes as soon as Home Assistant starts, not only after
  the first update.
- When Blue Iris doesn't answer the check for its installed and newest versions, the check is repeated at the next
  update (it waited another 6 hours) and no extra login is made.
- Actions such as `trigger_camera` now work on a camera that is briefly unavailable (for example after one failed
  update), instead of refusing it.
- Once Blue Iris rejects the username or password, the integration stops sending them everywhere (camera images
  included) until you re-authenticate; and a slow or lost login reply no longer asks you to re-authenticate.
- The Options form no longer fails to save when Blue Iris no longer has a camera, profile or schedule you had chosen:
  the form leaves such a choice out.
- `move_to_preset` refuses preset 0 (it would send Blue Iris an undocumented button); the snapshot actions refuse a
  filename of `.` or `..`.
- The Options and setup forms label the stream type field instead of showing its raw key.
- Camera types follow Blue Iris's numbering: a screen-capture camera (type 0) was treated as a Blue Iris system view
  (its sensors couldn't be chosen in Options and it ignored MQTT connectivity), and USB/Firewire/Analog cameras (type
  2) showed the generic device model "Camera". Every Blue Iris cycle view (a name starting with `@`) is recognised as
  a system view, and a group listing no cameras is a camera. Only the device model shown on the device page changes.
- `move_to_preset` accepts presets 1 to 40 (Blue Iris's range) and refuses higher numbers before sending anything.
- When Blue Iris refuses a command, its reason is shown also when Blue Iris gives it in the reply's `status` (as it does
  for PTZ), instead of "no reason given".
- The latest motion event snapshot asks Blue Iris for the alert image the way Blue Iris's own web interface does: by
  the alert's record number, the full-resolution image when Blue Iris kept one and its thumbnail otherwise (before, an
  alert without a full-resolution copy could give no image), and it never saves a video Blue Iris sends instead of an
  image as a `.jpg`.
- Saving the integration's Options now always takes effect. When the Blue Iris server's name is "BlueIris" (the
  integration's default title), the first save after setting up was silently not applied until Home Assistant
  restarted.
- When Blue Iris refuses a profile, schedule or update change, Home Assistant now shows Blue Iris's reason (for
  example "Blue Iris refused status: …") instead of an unexpected error with a traceback in the log.
- While Blue Iris can't be reached, the log no longer gets a warning for every attempt (about 7,000 a day); Home
  Assistant reports the outage once, and again when Blue Iris is back.
- MQTT messages from Blue Iris are now handled in the order they arrive, so a quick ON then OFF can no longer leave a
  sensor on.
- With **Hold Profile Changes** on, a profile change no longer sends the profile to Blue Iris a second time when Blue
  Iris already shows it held, and selecting the profile already held sends nothing. (Blue Iris reports the hold as
  text, which the integration did not recognise.)
- The integration no longer loads twice the first time it is set up.
- The Blue Iris **Software Update** entity now notices a new Blue Iris release within 6 hours (before, only after a
  restart or a new login, which could take days), offers Install only when the integration's Blue Iris user is an
  admin (Blue Iris refuses it otherwise), shows the install as in progress until Blue Iris reports the new version so it
  isn't started twice by mistake (a reload or restart in between ends that), and refuses a version number Blue Iris couldn't be sent correctly.
- The integration now validates its forms and actions with the same library Home Assistant uses (`probatio` from
  2026.10, `voluptuous` before), so it keeps loading when a later Home Assistant no longer installs `voluptuous`.
- **AI labels now match whole labels, as documented** ("case insensitive but must match exactly"). The memo was split
  into single words, so "teddy bear" turned on the Animal sensor through the default label `bear`, "hot dog" could
  match `dog`, and a label with a space could never be configured. Labels are now read whole, from any AI model, so
  you can add labels like `teddy bear` or `delivery van`. The Last Motion Event sensor's `labels` and
  `matched_labels` attributes list whole labels (`teddy bear`), no longer word fragments (`bear`, `teddy`).
- Camera snapshots and alert images no longer send your Blue Iris username and password with every request: they use
  the login session the integration already has (for snapshots as a cookie, so it is no longer in the address
  either). If the session has expired, the integration logs in again once and retries.
- Reconfigure no longer fills in your stored password (which sent it to the browser). Leave the password field empty to
  keep the current one, or type a new one.
- After an error, the setup, Reconfigure and re-authentication forms keep what you typed. Setup came back empty, and the
  others with the old values.
- When Blue Iris, or a proxy before it, answers with an error, a redirect or something that isn't Blue Iris's, the setup,
  Reconfigure, re-authentication and Options forms say so instead of "Cannot connect".
- Setting up or reconfiguring with a wrong username or password now says "Invalid authentication" instead of "Cannot
  connect".
- A reply from Blue Iris that the integration can't read is now reported as a failure instead of being taken as
  "nothing there". Before, such a camera list made every camera vanish (and offered their devices for deletion), an
  unreadable alert list was reported as "No Blue Iris alerts found", and a missing profile showed as the first
  profile. Now the last known cameras are kept, the snapshot action says the alert list couldn't be read, and the profile
  select shows unknown.
- When the integration has no lists yet and can't read them from Blue Iris, the options dialog closes and says why, instead of
  showing empty lists, so your camera and sensor choices can't be lost by saving it.
- A camera's **Connectivity** sensor shows unknown, instead of connected, until Blue Iris has reported the camera's
  state.
- Each camera's **Connectivity** sensor now starts from Blue Iris's own camera list, so a camera that is offline when
  Home Assistant starts shows as disconnected straight away, not as connected until Blue Iris next sends an MQTT
  message. The list is read again every 10 minutes; MQTT messages update the sensor in between.
- When the integration can't subscribe to its MQTT topic, Home Assistant now shows a repair notice and logs a warning,
  instead of the motion, audio, connectivity, DIO and external sensors silently not updating. The notice goes away by
  itself once the subscription succeeds (it is retried at every poll).
- With two or more Blue Iris servers that use the same camera short name, `trigger_camera`, `move_to_preset` and the
  snapshot actions now always act on the server of the camera you chose; before, they could act on another server's
  camera with that name.
- The README listed Home Assistant 2024.6 as the minimum version; it now says 2026.8.
