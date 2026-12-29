# <img src="custom_components/blueiris/brand/icon.png" alt="Blue Iris logo" width="42"> Blue Iris
![HomeAssistant](https://img.shields.io/badge/Home%20Assistant-Custom%20Integration-blue.svg)
![Maintenance](https://img.shields.io/badge/Maintained-Yes-brightgreen.svg)
![HA Version](https://img.shields.io/badge/Home%20Assistant-2026.8%2B-blue)

Home Assistant integration for **Blue Iris Video Security Software**.

This is/was designed (original design by elad-bar), heavily reviewed any changes not made by my keyboard, and tested by me. AI assisted with some design, code review and doc. 

Me: I've been writing/maintaining Blue Iris integrations for the last 16 years in some capacity. I've been helping to maintain elad-bar's integration for awhile now but wanted to start fresh with some newer HA/BI features that weren't available when that one was written. Please feel free to make suggestions - happy to discuss feature/ideas.

This integration allows Home Assistant to interact with your Blue Iris server, providing cameras, sensors, profile control, motion event tracking, snapshot support, and automation-friendly entities.

> [!WARNING]
> Do not install this over elad-bar's version. Remove that Blue Iris integration (both from the Integration page as well as from your HACS list)
> Both integrations use the same Home Assistant domain, so they cannot coexist.
>

> [!IMPORTANT]
> This integration also changes how the MQTT messages/topics are setup in Blue Iris to allow for multiple Blue Iris servers.
> Please see the linked Manual

📄 **Changelog**  
[CHANGELOG.md](https://github.com/kramttocs/ha-blueiris/blob/main/CHANGELOG.md)

📄 **Manual**  
[docs/bi-manual.md](https://github.com/kramttocs/ha-blueiris/blob/main/docs/bi-manual.md)

---

# Table of Contents

- [Credit](#credit)
- [Installation and Setup](#installation-and-setup)
  - [Requirements](#requirements)
  - [Installation via HACS](#installation-via-hacs)
- [Integration Configuration](#integration-configuration)
  - [Basic Setup](#basic-setup)
- [Integration Options](#integration-options)
- [AI Label Mapping](#ai-label-mapping)
- [Entities and Components](#entities-and-components)
  - [Binary Sensors](#binary-sensors)
  - [Last Motion Event Sensors](#last-motion-event-sensors)
  - [Motion Event Entities](#motion-event-entities)
  - [Server Sensors](#server-sensors)
  - [Update Sensors](#update-sensors)
  - [Camera Entity](#camera-entity)
  - [Profile and Schedule Selects](#profile-and-schedule-selects)
  - [Resume Schedule Button](#resume-schedule-button)
  - [Shield Switch](#shield-switch)
  - [Hold Profile Changes Switch](#hold-profile-changes-switch)
- [Services](#services)
  - [Latest Motion Event Snapshot](#latest-motion-event-snapshot)
  - [Current Camera Snapshot](#current-camera-snapshot)
  - [Snapshot URLs and Notification Behavior](#snapshot-urls-and-notification-behavior)
  - [Trigger Camera](#trigger-camera)
  - [Move to Preset](#move-to-preset)
  - [Reload](#reload)
- [Blueprint](#blueprint)
  - [Blue Iris - Last Motion Event Notifications](#blue-iris---last-motion-event-notifications)
- [Troubleshooting](#troubleshooting)
- [Known Limitations](#known-limitations)
- [Removing the Integration](#removing-the-integration)

---

# Credit

Really appreciate the support team at Blue Iris Software.

This integration builds upon the excellent work originally created by **elad-bar**.

---

# Installation and Setup

## Requirements

- **Home Assistant 2026.8.0 or later**
- A **Blue Iris 6 server** accessible from Home Assistant (checked on Blue Iris 6.1.9.4; Blue Iris 5 and earlier are
  not tested)
- A **user account** configured in Blue Iris
- A **Server Name** configured in Blue Iris settings (with more than one Blue Iris server, give each a different name: it
  keeps their MQTT events apart)
- To control **Profiles**, the user must have **Admin permissions**
- **MQTT integration (optional)** for real-time event updates

## Security notes

- **Use HTTPS with certificate verification when you can**, and always when Home Assistant reaches Blue Iris over the
  internet. Plain HTTP, and HTTPS with "verify SSL" turned off (for Blue Iris's self-signed certificates), are
  supported for servers on your local network, but credentials and images then travel unprotected.
- Images are fetched with the Blue Iris login session only; your username and password are never sent with them.
  Blue Iris needs the session in video URLs (images send it as a cookie). The integration never writes it to its own
  logs, but Home Assistant's stream component may include the video URL in its error log.
- The username and password are stored in Home Assistant's configuration for this integration, as for every
  integration. Reconfigure never shows the stored password; leave the field empty to keep it.

## Installation via HACS

1. Open **HACS**
2. Search for **Blue Iris**
3. Select **Blue Iris**
4. Click **Download**
5. Restart Home Assistant if prompted
6. Go to **Settings → Devices & services → Add integration**
7. Search for **Blue Iris**
8. Complete the integration setup

---

# Integration Configuration

## Basic Setup

`Configuration → Integrations → Add Integration → Blue Iris`

| Field | Type | Required | Default | Description |
| --- | --- | --- | --- | --- |
| Host | Textbox | Yes | None | Hostname or IP address of the Blue Iris server |
| Port | Textbox | Yes | 81 | HTTP port used to access the Blue Iris server |
| SSL | Toggle | Yes | Disabled | Whether SSL is enabled |
| Verify SSL | Toggle | Yes | Enabled | Whether to verify the SSL certificate |
| Username | Textbox | No | — | Username for Blue Iris |
| Password | Textbox | No | — | Password for Blue Iris |

To change any of these later (for example after the Blue Iris PC gets a new address or moves to HTTPS), open the
integration and choose **Reconfigure**. The new details are checked before they are saved, the integration reloads
with them, and your entities, devices and Options stay as they are. The address must reach the same Blue Iris server,
which is checked by its Server Name in Blue Iris; to use another server, add it as a new integration entry. Enter the
address Blue Iris itself answers on: one that redirects to another address, as some reverse proxies do, is refused.

---

# Integration Options

`Configuration → Integrations → Blue Iris → Options`

| Field | Type | Required | Default | Description |
| --- | --- | --- | --- | --- |
| Stream Type | Drop-down | Yes | H264 | Defines the stream type |
| Enable Camera Streaming | Toggle | Yes | False | Enables Home Assistant Stream component |
| Allowed Cameras | Multi-select | No | — | Controls which Blue Iris cameras are exposed as camera entities |
| Allowed Profiles | Multi-select | No | — | Controls which profiles are available in the Profile select |
| Allowed Schedules | Multi-select | No | — | Controls which schedules are available in the Schedule select |
| Motion Sensors | Multi-select | No | — | Cameras that get Motion (and Person, Vehicle, Animal) sensors, a Last Motion Event sensor and a Motion Event entity |
| Audio Sensors | Multi-select | No | — | Cameras that get an Audio sensor; only cameras with audio in Blue Iris are listed |
| Connectivity Sensors | Multi-select | No | — | Cameras that get a Connectivity sensor |
| DIO Sensors | Multi-select | No | — | Cameras that get a DIO (digital input) sensor |
| External Sensors | Multi-select | No | — | Cameras that get an External sensor |

When any Motion Sensors are selected, a second page asks for the AI Label Mapping (see below). Saving the Options
reloads the integration with them. The motion, audio, connectivity, DIO and external sensors are updated by the MQTT
messages Blue Iris sends, so they need Home Assistant's MQTT integration (Home Assistant shows a notice if it's
missing).

The lists show what the integration last read from Blue Iris: a camera added there shows within about 10 minutes, a profile or
schedule within about 6 hours, and all of them at once after a reload. A camera, profile or schedule you chose earlier that Blue Iris doesn't list at
the moment isn't shown, but it stays chosen, and works again when Blue Iris lists it again (after a reload, if it was missing when
the integration started).

### Stream Type Notes

- **H264** uses Blue Iris `temp.m3u8` / HLS and is the default.
- **H264 TS** uses Blue Iris `temp.ts` and may work better for some users, especially Blue Iris cycle/group cameras.
- If live streaming is disabled, Home Assistant falls back to still-image refresh behavior, which may appear choppy.
- **H264 Raw** and **MJPEG** are experimental and may not behave as live streams in all Home Assistant camera views.

### Removing camera devices

To remove a Blue Iris camera from Home Assistant, first remove that camera from all relevant integration options, such as Allowed Cameras, Motion Sensors, Connectivity Sensors, Audio Sensors, DIO Sensors, and External Sensors. Save the options (the integration reloads). Once the integration no longer provides entities for that camera, Home Assistant will allow the camera device to be deleted from the device page.

---

# AI Label Mapping

`Configuration → Integrations → Blue Iris → Options → Second Page`

This page is only visible if at least one **Motion Sensor camera** is selected on the previous page.

| Field Name | Type | Required | Default | Description |
| --- | --- | --- | --- | --- |
| Person Labels | Drop-down (multi) | No | `person` | Defines which model labels should be classified as **Person** |
| Vehicle Labels | Drop-down (multi) | No | `bicycle`, `car`, `motorcycle`, `bus`, `train`, `truck`, `boat`, `airplane` | Defines which model labels should be classified as **Vehicle** |
| Animal Labels | Drop-down (multi) | No | `bird`, `cat`, `dog`, `horse`, `sheep`, `cow`, `elephant`, `bear`, `zebra`, `giraffe` | Defines which model labels should be classified as **Animal** |

Labels are **case insensitive but must match exactly**. A label may contain spaces (for example `teddy bear`); it matches only the whole label, never a single word of it.

Example:

```text
bear → matches
polar-bear → does not match
```

---

# Entities and Components

## Binary Sensors

Camera-based sensors include:

- Motion (General, Person, Vehicle, Animal)
- Audio
- Connectivity
- DIO
- External

Server sensors:

- Alerts

## Last Motion Event Sensors

Each camera configured with **Motion Sensors** also provides a **Last Motion Event sensor**.

Example entity:

```text
sensor.driveway_last_motion_event
```

Example state:

```text
Person detected
```

Example attributes:

| Attribute | Description |
| --- | --- |
| `event_type` | Motion event type |
| `last_detection` | Timestamp of the most recent event |
| `memo` | Raw memo from Blue Iris |
| `labels` | AI labels detected |
| `matched_labels` | Labels matching configured AI categories |
| `stored_path` | Path to the locally saved latest motion-event snapshot, if one has been saved |

When a new event occurs, the stored snapshot path is cleared until a new snapshot is saved.

To get the event's image, call the `latest_motion_event_snapshot` service (it saves the Blue Iris alert image and
returns `snapshot_url`, `local_snapshot_url` and `saved_path`), or use the camera through Home Assistant, for example
`/api/camera_proxy/camera.<name>` in a Companion App notification.

### Why Last Motion Event Sensors Matter

These sensors are designed to be automation-friendly and work especially well for notifications, camera-specific logic, and alarm-aware workflows.

If you want a ready-to-use notification setup based on these sensors, see the motion-focused blueprint below.

## Motion Event Entities

Each camera configured with **Motion Sensors** also has a **Motion Event** entity (for example
`event.driveway_motion_event`). It records an event each time Blue Iris reports motion on the camera; its state is the
time of the latest one. The event type says what Blue Iris's AI saw, using your AI Label Mapping: `motion` (nothing
matched), `motion_person`, `motion_vehicle`, `motion_animal`, or `motion_multi` (more than one kind). Each event also
carries `labels`, `matched_labels` and `memo`.

Use it to trigger automations on a kind of detection, in the UI or in YAML:

```yaml
triggers:
  - trigger: state
    entity_id: event.driveway_motion_event
conditions:
  - condition: template
    value_template: >
      {{ trigger.to_state.attributes.event_type == 'motion_person'
         and trigger.to_state.last_updated - as_datetime(trigger.to_state.state) < timedelta(seconds=1) }}
```

The second half of the condition is for the moment after Blue Iris was away: the entity then comes back with its last
event, which isn't a new one.

A restart or reload never fires an event by itself, and motion ending isn't an event.

## Server Sensors

The **Server device** has these sensors:

- **Connection Health**: Healthy when the last update from Blue Iris worked, Unhealthy when it didn't. Automations and
  templates see `connected` and `unhealthy`, and `unavailable` when Home Assistant started while Blue Iris was away: then the
  integration isn't set up until Blue Iris answers. While it is unhealthy, its attributes say why (open the sensor, then ⋮ and
  **Details**):

  | `reason` | Meaning |
  | --- | --- |
  | `server_unreachable` | No answer: Blue Iris or its computer is off, restarting or unreachable |
  | `auth_failed` | Blue Iris rejected the username or password; Home Assistant asks for new ones |
  | `server_error` | Something answers, but with an error, a refusal or a redirect to another address |
  | `unreadable_reply` | Something answers, but not as Blue Iris does, for example a web page of a proxy |
  | `reconnecting` | Rare: an update was interrupted before Blue Iris answered; the next one settles it |

  When only the camera list or the version check doesn't come, the rest goes on with what was read last: the log says so,
  and it is tried again at each update.

  `last_error` holds the error itself, such as "Blue Iris answered with an error (HTTP 500)". The other attributes include
  the time of the last successful update, the failure counts, the Blue Iris version and the current profile and schedule.
- **Uptime** (diagnostic): when Blue Iris started; it changes only when Blue Iris restarts.
- **CPU Usage** (diagnostic): the CPU use Blue Iris reports for its computer, in percent.
- **Memory Usage** (diagnostic): how full the memory of Blue Iris's computer is, in percent.

## Update Sensors

The **Server device** includes a **Software Update** entity that shows when a newer Blue Iris version is available.
The installed and newest versions are checked at startup and every 6 hours.

When the integration's Blue Iris user is an admin, **Install** asks Blue Iris to update itself. The entity then shows
the install as in progress until Blue Iris reports the new version (for at most 30 minutes), so it isn't started twice
by mistake. Reloading the integration or restarting Home Assistant in between ends that.

## Camera Entity

Camera entities represent each selected Blue Iris camera.

Default state:

```text
Idle
```

## Profile and Schedule Selects

The **Server device** provides admin-only select entities for Blue Iris profile and schedule control.

- **Profile** select: changes the active Blue Iris profile.
- **Schedule** select: changes the active Blue Iris schedule.

The available choices are controlled by the **Allowed Profiles** and **Allowed Schedules** options. Profiles and
schedules you add, rename or remove in Blue Iris show here within about 6 hours, or after Blue Iris restarts; reload the
integration to see them at once. When Blue Iris takes the admin rights away from the integration's user, the selects,
switches and the Resume Schedule button become unavailable until it gives them back. If the user had no admin rights when
the integration started, reload the integration after giving them.

A change counts as done only when Blue Iris shows it. Otherwise Home Assistant shows an error that says so.

## Resume Schedule Button

Shown on the Blue Iris server device when the integration's Blue Iris user is an admin. A profile chosen from Home
Assistant stops Blue Iris's schedule from changing profiles: held with **Hold Profile Changes** on, or until the
schedule's next change with it off. Press **Resume Schedule** (or use `button.press` in an automation) to hand profile
changes back to the schedule. When the schedule already runs, pressing it does nothing.

## Shield Switch

Shown on the Blue Iris server device when the integration's Blue Iris user is an admin. It mirrors Blue Iris's global
**Shield**: on means Blue Iris's alerts are armed (or arming: Blue Iris's yellow Shield, a timed move from off to on);
off disarms them (Blue Iris shows "Disarmed"). Turning it on or off
from Home Assistant, or from an automation (for example, off when someone arrives home), changes Blue Iris; the switch
shows the change only once Blue Iris confirms it.

## Hold Profile Changes Switch

The **Server device** also provides a **Hold Profile Changes** config switch.

This switch does not immediately call Blue Iris when toggled. Instead, it controls how future profile changes behave:

- When off, selecting a profile sends the profile change normally.
- When on, selecting a profile uses Blue Iris hold behavior so the selected profile is held instead of being overridden by the schedule.
  
---

# Services

## Latest Motion Event Snapshot

Saves the latest Blue Iris alert image for a selected camera and returns motion event metadata.

The Home Assistant user who runs it, also through a script, needs control of the camera; automations always have it. If the picture can't be
fetched or saved, the previous one stays as it was and the error says why. With a public copy, both pictures are written before
either takes the old one's place; should the public one then still be refused, the error names it and only the private one is new.
Snapshots of one camera are taken in turn. An alert saved only as a video has no picture.

This service is intended for motion-event notifications. It uses Blue Iris alert data rather than a live camera still image, so the saved image should better match the most recent Blue Iris alert for that camera.

> [!NOTE]
> This currently fetches the latest Blue Iris alert image for the selected camera. It is not yet exact MQTT-event correlation. If another alert occurs before the service runs, Blue Iris may return that newer alert image.

The service asks for the alert by its record number: the full JPEG image when Blue Iris saved a high-resolution one, otherwise the alert's thumbnail. If that gives no image, it tries the alert's image file by name.

To receive hi-res alert images, Blue Iris must be configured to save alert JPEGs for the camera.

| Field | Required | Description |
| --- | --- | --- |
| `entity_id` | Yes | Camera entity |
| `filename` | No | Optional filename stored under the Home Assistant local media directory under `blueiris/` |
| `create_public_copy` | No | Also save a copy under `/config/www/blueiris` and return `public_snapshot_url`. This is useful for legacy notification clickAction URLs, but the public copy is accessible without Home Assistant authentication via `/local/blueiris/`. Default is `false`. |

If `filename` is omitted, the integration automatically uses:

```text
<camera_id>_latest_motion.jpg
```

Example:

```yaml
action: blueiris.latest_motion_event_snapshot
target:
  entity_id: camera.driveway
```

Saved file:

```text
<media>/blueiris/driveway_latest_motion.jpg
```

Accessible in Home Assistant as:

```text
/media/local/blueiris/driveway_latest_motion.jpg
```

Example with optional public copy:

```yaml
action: blueiris.latest_motion_event_snapshot
target:
  entity_id: camera.driveway
data:
  create_public_copy: true
```

When `create_public_copy` is enabled, an additional copy is saved to:

```text
/config/www/blueiris/driveway_latest_motion.jpg
```

and returned as:

```text
/local/blueiris/driveway_latest_motion.jpg
```

Useful response fields include:

```yaml
snapshot_source: alert
snapshot_url: /media/local/blueiris/driveway_latest_motion.jpg
local_snapshot_url: /media/local/blueiris/driveway_latest_motion.jpg
saved_path: /media/blueiris/driveway_latest_motion.jpg
saved_filename: driveway_latest_motion.jpg
alert_ref: ...
alert_record: ...
alert_memo: ...
alert_file: ...
alert_clip: ...
alert_offset: ...
alert_msec: ...
alert_res: ...
public_snapshot_url: /local/blueiris/driveway_latest_motion.jpg
public_saved_path: /config/www/blueiris/driveway_latest_motion.jpg
```

`public_snapshot_url` and `public_saved_path` are only returned when `create_public_copy: true` is used.

## Current Camera Snapshot

Saves the current live still image for a selected Blue Iris camera. The Home Assistant user who runs it needs control of
the camera, as for the snapshot above.

Use this service when you want a current camera image rather than the latest Blue Iris alert image.

| Field | Required | Description |
| --- | --- | --- |
| `entity_id` | Yes | Camera entity |
| `filename` | No | Optional filename stored under the Home Assistant local media directory under `blueiris/` |
| `create_public_copy` | No | Also save a copy under `/config/www/blueiris` and return `public_snapshot_url`. This is useful for legacy notification clickAction URLs, but the public copy is accessible without Home Assistant authentication via `/local/blueiris/`. Default is `false`. |

If `filename` is omitted, the integration automatically uses:

```text
<camera_id>_current.jpg
```

Example:

```yaml
action: blueiris.current_camera_snapshot
target:
  entity_id: camera.driveway
```

Saved file:

```text
<media>/blueiris/driveway_current.jpg
```

Accessible in Home Assistant as:

```text
/media/local/blueiris/driveway_current.jpg
```

Example with optional public copy:

```yaml
action: blueiris.current_camera_snapshot
target:
  entity_id: camera.driveway
data:
  create_public_copy: true
```

The service response includes `snapshot_source: current` so automations and debugging can confirm that a live still image was saved.

## Snapshot URLs and Notification Behavior

Snapshot services save the primary image under Home Assistant local media and return:

```text
/media/local/blueiris/...
```

This is the recommended default because local media is protected by Home Assistant authentication.

Telegram and Companion App notifications handle images differently:

- Telegram notifications should use `saved_path`. Home Assistant reads the local file and uploads the actual photo to Telegram.
- Companion App notifications should use `snapshot_url` or `local_snapshot_url`. The mobile device must be able to reach Home Assistant to load the image.

Example Telegram image field:

```yaml
file: "{{ bi_snapshot.saved_path }}"
```

Example Companion App image field:

```yaml
image: "{{ bi_snapshot.snapshot_url }}?v={{ now().timestamp() }}"
```

If Home Assistant is not externally accessible and the phone is away from the local network without VPN, Tailscale, Nabu Casa, or another remote-access method, the Companion App notification may still arrive but the image may not display.

For legacy/custom automations that need a raw public image URL, use:

```yaml
create_public_copy: true
```

This returns:

```yaml
public_snapshot_url: /local/blueiris/...
public_saved_path: /config/www/blueiris/...
```

Public copies are accessible without Home Assistant authentication. Only enable this when you understand the privacy tradeoff.

## Trigger Camera

Triggers a camera or camera group manually. A group is expanded: each of its cameras is triggered once, even when a
group and one of its cameras are both targeted. If Blue Iris doesn't confirm a camera, the action fails and names it;
the other cameras are still triggered. While Blue Iris hasn't answered yet (at most 10 seconds), the same trigger for the
same camera isn't sent again.

The Home Assistant user who runs it, also through a script, needs control of every camera it reaches; automations always
have it. For a group's cameras that Home Assistant doesn't show, control of the group is what counts.

The target can be Blue Iris camera entities, their devices, or an area, floor or label: only the Blue Iris cameras
in it are used (other integrations' cameras in the same area are left out). For example:

```yaml
action: blueiris.trigger_camera
target:
  area_id: garden
```

## Move to Preset

Moves a PTZ camera to a configured preset (`preset`: a whole number from 1 to 40). It takes the same targets, and needs the
same control, as Trigger Camera. For a group, area, device, floor or label, the cameras Blue Iris says have no PTZ are
left out, and the action is refused when that leaves none. A camera named directly that Blue Iris says has no PTZ is
refused, and nothing is sent. A camera for which Blue Iris doesn't say either way is sent the preset.

```yaml
action: blueiris.move_to_preset
target:
  device_id: <the camera's device>
data:
  preset: 2
```

## Reload

The integration needs no action of its own for this. Choose **Reload** from the menu (⋮) on its page, or use Home
Assistant's **Reload config entry** action and pick the Blue Iris entry. In YAML, any of its entities gives the entry's ID:

```yaml
action: homeassistant.reload_config_entry
data:
  entry_id: "{{ config_entry_id('sensor.blue_iris_server_connection_health') }}"
```

---

# Blueprint

## Blue Iris - Last Motion Event Notifications

I strongly suggest checking out this blueprint if you want to see one way the last motion event sensor can be used.

The blueprint uses the integration’s:

- **Last Motion Event sensors**
- **camera entities**
- **latest motion event snapshot service**, which saves the latest Blue Iris alert image

to create alarm-aware and camera-specific motion notifications with optional mute support.

### What the Blueprint Adds

- Notifications from multiple Blue Iris `*_last_motion_event` sensors using one automation
- Filtering by motion `event_type` values such as:
  - `motion_person`
  - `motion_vehicle`
  - `motion_animal`
  - `motion_multi`
  - `motion`
- Camera-specific suppression by alarm state:
  - `armed_home`
  - `armed_away`
  - `armed_night`
  - `armed_vacation`
- Snapshot image support using the integration’s saved latest Blue Iris alert image
- Optional dynamic dashboard navigation per camera
- Optional mute action support using a helper and companion automations

### Install Blueprint

[![Import Blueprint](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https://raw.githubusercontent.com/kramttocs/ha-blueprints/main/Automations/blueiris-last-motion-event-notifications.yaml)

### Full Blueprint Documentation

For full setup instructions, inputs, examples, and optional companion mute automations, see the blueprint documentation in the **ha-blueprints** repository:

- Blueprint source: [`Automations/blueiris-last-motion-event-notifications.yaml`](https://github.com/kramttocs/ha-blueprints/blob/main/Automations/blueiris-last-motion-event-notifications.yaml)
- Blueprint documentation: [`https://github.com/kramttocs/ha-blueprints`](https://github.com/kramttocs/ha-blueprints/tree/main)

### Notes

- The blueprint assumes the following naming relationship:
  - `sensor.<camera_object_id>_last_motion_event`
  - `camera.<camera_object_id>`
- The blueprint supports notifications with or without a locally saved snapshot image.
- If you use the optional mute action, follow the companion automation setup in the blueprint documentation.

---

# Troubleshooting

- **Check Connection Health** on the Blue Iris server device first (see [Server Sensors](#server-sensors)).
- **Repair notices** (Settings → System → Repairs): "Authentication expired for" your server (Blue Iris rejected the
  stored username or password: open it and enter the ones it accepts now; it also shows when Blue Iris refuses the login for
  another reason, such as the user's allowed hours or a ban, which **Connection Health**'s details may name), "Blue Iris can't receive MQTT events" (the MQTT subscription
  failed: check the MQTT integration's connection to your broker), "Blue Iris sensors need MQTT" (sensors are
  selected but the MQTT integration isn't set up), "Check the Blue Iris schedule selection" (open the Options, check the
  schedules and save), and "Blue Iris hasn't listed its schedules yet" (reload the integration when Blue Iris is running).
- **Logs:** on the integration's page choose **Enable debug logging**, reproduce the problem, then **Disable debug
  logging** to download the log. The integration never writes your password or Blue Iris session to the log, but with debug
  logging it writes what Blue Iris sends about motion and alerts (labels, memos, file names) and the commands sent to it (such
  as the camera, the profile or schedule, and a preset as 100 and its number): look it through before you share it.
- **Diagnostics:** **Download diagnostics** on the integration's page gives a summary to attach to an issue; it
  contains no password or session.
- **Sensors that never change:** check that Blue Iris sends its MQTT alerts (see `bi-manual.md`) and that the server
  name in the topics matches the Blue Iris system name.

# Known Limitations

- Motion, Person, Vehicle and Animal sensors start "off" after a restart until Blue Iris sends a new event, and the
  Last Motion Event sensor starts "unknown".
- AI detections are read from the alert's memo (`&MEMO`); the snapshot actions return Blue Iris's latest alert, which
  may not be exactly the one that triggered an automation if two arrive close together.
- Without MQTT, camera availability follows Blue Iris's camera list, read every 10 minutes.
- A camera removed from Blue Iris becomes unavailable at the next read of the camera list, within about 10 minutes.
- A camera or the server renamed in Blue Iris shows its new name on its Home Assistant device after a reload.
- A camera added to Blue Iris is offered in the Options within about 10 minutes, or at once after a reload, and appears once
  you choose it. Entities are made when the integration starts, for what Blue Iris lists then: a chosen camera that was missing
  at that moment appears after a reload.
- Motion that Blue Iris reports in the moment the integration loads turns its sensors on but records no Motion Event.
- Triggering a camera from Home Assistant turns on its External sensor, if you chose one, not its Motion sensor. Motion that starts
  during such a trigger is reported only with two settings in Blue Iris: see the tip under "Cameras" in
  [docs/bi-manual.md](https://github.com/kramttocs/ha-blueiris/blob/main/docs/bi-manual.md).

# Removing the Integration

1. On the Blue Iris integration's page, open the menu (⋮) and choose **Delete**. Its entities, devices and repair
   notices are removed with it.
2. Optionally delete the saved snapshots: the `blueiris` folder in your local media folder, and `www/blueiris` if you
   used `create_public_copy`.
3. Optionally remove the MQTT alert actions you added in Blue Iris for this integration.
4. If you installed it through HACS, remove it there too and restart Home Assistant.
