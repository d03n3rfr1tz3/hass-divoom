# hass-divoom
[![HACS Validation](https://github.com/d03n3rfr1tz3/hass-divoom/actions/workflows/hacs.yml/badge.svg)](https://github.com/d03n3rfr1tz3/hass-divoom/actions/workflows/hacs.yml)
[![Hassfest Validation](https://github.com/d03n3rfr1tz3/hass-divoom/actions/workflows/hassfest.yml/badge.svg)](https://github.com/d03n3rfr1tz3/hass-divoom/actions/workflows/hassfest.yml)
[![version](https://img.shields.io/github/manifest-json/v/d03n3rfr1tz3/hass-divoom?filename=custom_components%2Fdivoom%2Fmanifest.json)](https://github.com/d03n3rfr1tz3/hass-divoom/releases/latest)

**Divoom Integration for Home Assistant**

Allows you to send commands to your Divoom device through Home Assistant actions. Every mode your device supports has its own action, like
`divoom.clock` or `divoom.light`, with all its parameters available in the UI. It allows you to control your Divoom device in your automations
and scripts however you want. Currently no reading commands or sensors are implemented. Just send controls/animations to your Divoom device
through the actions.

The older `notify.NOTIFIER_NAME` service still works, so existing automations keep running. See
[Legacy: Notify Service](#legacy-notify-service).

## Table of Contents
  * [Requirements](#requirements)
      - [Bluetooth Proxy](#bluetooth-proxy)
      - [Bluetooth Hardware](#bluetooth-hardware)
      - [Bluetooth Pairing](#bluetooth-pairing)
  * [Installation](#installation)
    + [Easy Installation](#easy-installation)
    + [Manual Installation](#manual-installation)
  * [Configuration](#configuration)
    + [Easy Configuration](#easy-configuration)
    + [Manual Configuration](#manual-configuration)
  * [Usage](#usage)
    + [Basic Modes](#basic-modes)
    + [Examples](#examples)
      - [MODE alarm](#mode-alarm)
      - [MODE brightness](#mode-brightness)
      - [MODE clock](#mode-clock)
      - [MODE connect](#mode-connect)
      - [MODE countdown](#mode-countdown)
      - [MODE datetime](#mode-datetime)
      - [MODE design](#mode-design)
      - [MODE disconnect](#mode-disconnect)
      - [MODE effects](#mode-effects)
      - [MODE game](#mode-game)
      - [MODE gamecontrol](#mode-gamecontrol)
      - [MODE image](#mode-image)
      - [MODE keyboard](#mode-keyboard)
      - [MODE light](#mode-light)
      - [MODE lyrics](#mode-lyrics)
      - [MODE memorial](#mode-memorial)
      - [MODE noise](#mode-noise)
      - [MODE off](#mode-off)
      - [MODE on](#mode-on)
      - [MODE playstate](#mode-playstate)
      - [MODE radio](#mode-radio)
      - [MODE raw](#mode-raw)
      - [MODE scoreboard](#mode-scoreboard)
      - [MODE signal](#mode-signal)
      - [MODE sleep](#mode-sleep)
      - [MODE store](#mode-store)
      - [MODE temperature](#mode-temperature)
      - [MODE text](#mode-text)
      - [MODE timer](#mode-timer)
      - [MODE visualization](#mode-visualization)
      - [MODE volume](#mode-volume)
      - [MODE weather](#mode-weather)
    + [Legacy: Notify Service](#legacy-notify-service)
      - [YAML vs UI](#yaml-vs-ui)
    + [Examples per Device](#examples-per-device)
  * [Troubleshooting](#troubleshooting)
    + [Cannot connect](#cannot-connect)
    + [GIF does not work](#gif-does-not-work)
  * [Development](#development)
    + [Running Tests](#running-tests)
  * [Credits](#credits)

## Requirements
For this component to actually have a chance to work, it needs a Bluetooth Classic connection. Unlike Bluetooth Low Energy (BLE), Bluetooth Classic,
as the name already indicates, is a bit older. Therefore it brings some difficulties with it, which you might not expect, when you only know BLE
devices. One for example is that the Bluetooth Proxies from Home Assistant/ ESPHome only support BLE and therefore cannot be used with this
component. Another one is the support in Python itself. While a Bluetooth Classic connection is supported natively by Python, the pairing process
is not. That's why you very likely have to do some manual work, if you somehow did not do it already.

#### Bluetooth Proxy
As an alternative for directly connecting your Home Assistant via Bluetooth to your Divoom device, you can use my [Bluetooth Proxy for ESP32](https://github.com/d03n3rfr1tz3/esp32-divoom).
With this you don't have to fiddle around with Bluetooth Pairing in your Home Assistant. It's currently still quite new, so there might be some minor issues here and there.
If you are using my Bluetooth Proxy for ESP32, you can skip the whole Bluetooth Hardware and Bluetooth Pairing parts of this documentation.

The Bluetooth Proxy can either be flashed as its own firmware or be built as an [ESPHome](https://esphome.io/) component, which lets you adopt and update it from your
ESPHome dashboard. This integration works with both variants the same way. Not to be confused with ESPHome's own Bluetooth Proxy, which only
supports BLE.

#### Bluetooth Hardware
Of course you need Bluetooth hardware for that. It does not matter if you use the integrated Bluetooth controller of a Raspberry Pi 3/4/5 or an
additional dongle. As long as it supports a classic Bluetooth connection via RFCOMM, you are good to go. When in doubt, just try it or have a
look at the following part of the Home Assistant documentation: https://www.home-assistant.io/integrations/bluetooth/

If your host has more than one Bluetooth adapter, set the optional `adapter` to the MAC address of the one you paired with. Otherwise the
system picks one for you, which might not be the paired one. `bluetoothctl list` shows you the adapters of your host with their MAC addresses.

#### Bluetooth Pairing
As described above, you need to pair your Divoom device at least once to your Home Assistant device. After the pairing is done, this component
can connect to your Divoom device anytime it's needed, even after restarting your Home Assistant. You have multiple possibilities to pair your
Home Assistant to your Divoom device. The following commands can be used to pair your devices. Use them via SSH.

* `bluetoothctl` and then `pair DIVOOM_DEVICE_MAC` and optionally also `connect DIVOOM_DEVICE_MAC` \
OR
* `rfcomm connect HCI_DEVICE DIVOOM_DEVICE_MAC DIVOOM_DEVICE_PORT`

Choose what fits your Home Assistant installation or host system best. `bluetoothctl` is the more modern way and should be available even on
very basic HASS.io installations. `rfcomm` and maybe even `hciconfig hci0 up` beforehand is an older way. Obviously you have to fill in
some placeholders above.

* `HCI_DEVICE`: The id of your Bluetooth controller. Typically just `hci0`, especially if you are using integrated Raspberry Pi Bluetooth.
* `DIVOOM_DEVICE_MAC`: The MAC address of your Divoom device. You can either get it via the Divoom App or by scanning for it.
* `DIVOOM_DEVICE_PORT`: The port of your Divoom device. Typically it's just `1`, but on some audio-supported devices, like the Timoo, Tivoo or Ditoo it might be `2`. Timebox and Timebox Mini are also a special case with their `port: 4`.

## Installation
First we need to install the component. That can be done in two ways: Easy or Manual

### Easy Installation

[![Open your Home Assistant instance and open a repository inside the Home Assistant Community Store.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=d03n3rfr1tz3&repository=hass-divoom&category=integration)

* Use HACS
* ...
* Profit

### Manual Installation

* Download the repository. If you know git, a clone is fine. If not,
  just download https://github.com/d03n3rfr1tz3/hass-divoom/archive/main.zip
  to get the most recent code in a ZIP file.
* Copy the corresponding content of the ZIP file into `custom_components\divoom` in your Home Assistant
  configuration directory.
* Create a directory named `pixelart` in your Home Assistant configuration directory,
  for images that you may want to display on your device.
* Optionally copy the content of the `pixelart` directory from the ZIP file

## Configuration
Second we need to enable/ configure the component. Again that can be done in two ways: Easy or Manual

### Easy Configuration

* Go to Integrations
* If there is an auto-discovered entry, you are lucky and can skip two steps
* Use `Add Integration` and Search for `Divoom`
* Choose your Divoom device from the list of discovered Bluetooth devices
* Choose a `port`. Keep `Auto` to look up the Bluetooth channel of your device on every connect (the Aurabox always uses `4`). If the lookup fails, the usual port of the device type is used. If that doesn't work, try `1`, `2`, `4` or all the other digits.
  Via the [Bluetooth Proxy for ESP32](https://github.com/d03n3rfr1tz3/esp32-divoom), `Auto` needs ESP32-Divoom v2.2.1 or newer.
* Select your device type (e.g. `pixoo`, `ditoo` and such)
* Click Send and then Finish

After that your device can be picked in every `divoom.*` action.

Beware that the UI configuration currently does not fully support my [Bluetooth Proxy for ESP32](https://github.com/d03n3rfr1tz3/esp32-divoom).
Currently it is supported through auto-discovery via ZeroConf, as well as through the UI configuration by setting the `host` option. It does not
add to the list of discovered Bluetooth devices, which means you have to manually type the MAC address in that case.

### Manual Configuration
This is the legacy and deprecated way and only recommended, if the Easy Configuration does not work for you.
A device configured like this has no config entry and therefore cannot be picked in the
`divoom.*` actions. It is controlled through its `notify.NOTIFIER_NAME` service instead,
which is described in [Legacy: Notify Service](#legacy-notify-service).

This can be done by manually adding the following snippet to your `configuration.yaml`
and filling in the capitalized placeholders. You can create a notify service for every
Divoom device you have, therefore allowing you to add multiple of these snippets.

```yaml
notify:
  - name: NOTIFIER_NAME
    platform: divoom
    adapter: "BLUETOOTH_ADAPTER_MAC_ADDRESS"
    host: "PROXY_HOST_OR_IP"
    mac: "DIVOOM_DEVICE_MAC_ADDRESS"
    port: DIVOOM_DEVICE_PORT
    device_type: "DIVOOM_DEVICE_TYPE"
    media_directory: "pixelart"
    escape_payload: false
```

* `name` (Recommended): The name for the notify service.
* `adapter` (Optional): The MAC address of the local Bluetooth adapter to connect through.
  Just leave it out, if your host has only one Bluetooth adapter.
* `host` (Optional): The host or IP of your ESP32 with flashed [Bluetooth Proxy](https://github.com/d03n3rfr1tz3/esp32-divoom).
  Beware, that an ESPHome BLE Proxy does not work, because Divoom is using Bluetooth Classic and not Bluetooth Low-Energy.
  Just leave it out, if you want your Home Assistant to directly connect via Bluetooth.
* `mac` (Required): The Bluetooth MAC address for the Divoom device.
* `port` (Optional): The Bluetooth channel for the Divoom device. Typically 1, but might be 2 for some devices with audio features.
* `device_type`: The concrete type of your Divoom device. \
  Currently `aurabox`, `backpack`, `ditoo`, `ditoomic`, `flowtoo`, `minitoo`, `pixoo`, `pixoomax`, `tiivoo2`, `timebox`, `timeboxmini`, `timoo` and `tivoo` are supported.
  `timebox` is the Timebox Evo, while the classic Timebox uses `timeboxmini`.
  If you have a different device, you might try one that's most similar to yours.
* `media_directory` (Required): A directory, relative to the configuration dir, containing image
  files in GIF format. The component will use these to display static or animated images on the device.
* `escape_payload` (Optional): Adds escaping of the payload, which might be important for some older Divoom devices with
  older firmware (afaik some old Timebox versions). Deactivated by default, because newer versions don't need that.
* `send_delay` (Optional): Minimum gap in milliseconds between two messages sent to the device, from 0 to 250.
  Leave it out to use the default of the device type. Can also be changed in the UI via Reconfigure.

Here is an example of how it could look.
```yaml
notify:
  - name: Divoom Pixoo
    platform: divoom
    mac: "12:34:56:78:9A"
    port: 1
    device_type: "pixoo"
    media_directory: "pixelart"
    escape_payload: false
```

```yaml
notify:
  - name: Divoom Ditoo
    platform: divoom
    host: "192.168.0.123"
    mac: "12:34:56:78:9A"
    port: 2
    device_type: "ditoo"
    media_directory: "pixelart"
    escape_payload: false
```

## Usage

This custom component provides one action per mode of your Divoom device,
so the UI shows you exactly which parameters a mode has, which of them are
required and what they mean.

### Basic Modes
The general structure for all modes is similar, but each mode has different parameters. Below the example
of the basic structure, you can find a documentation of each mode. Not all modes are supported across
all devices. If in doubt, look into your mobile app if your device even has the corresponding feature
and then look into the example files for your specific device.

```yaml
action: divoom.MODE
data:
  device: YOUR_DIVOOM_DEVICE
  parameter: value
```

`device` is required and picks the device you want to talk to.
In the UI it is a dropdown listing your configured Divoom devices. In YAML just put in the name of your configured Divoom device.

`disconnect_after` is optional and available for every mode except `connect` and `disconnect`.
Set it to `true` to release the connection right after that action, even if it fails. For a sequence
of actions, set it only on the last one. As with `divoom.disconnect`, this also stops an animated
marquee background streamed by Home Assistant.

If your device does not support the mode you are calling, the action fails with an error telling you
so, instead of silently doing nothing.

### Examples

#### MODE alarm
Sets an alarm. You might have to experiment with the options your Divoom device supports and what it actually changes. Unsupported values will be ignored or if possible directly zeroed by this component, to prevent strange behavior.

| Parameter     | Required | Description |
| ---           | :---:    | --- |
| `number`      |          | The concrete slot for the alarm. For the actual amount of slots you might have to look into the phone app. |
| `value`       |          | The concrete time for when the alarm should happen in the format `hh:mm`. The three-part format `hh:mm:ss` is accepted as well. Leave it empty to clear the slot. |
| `weekday`     |          | The typical list of weekdays for when the alarm should happen. |
| `alarmmode`   |          | The alarm mode. Look into your phone app for what is supported by your Divoom device. |
| `triggermode` |          | The trigger mode. Look into your phone app for what is supported by your Divoom device. |
| `frequency`   |          | The radio frequency to set. |
| `volume`      |          | The volume of the alarm. The Pixoo, Pixoo Max and Backpack only know `0` for sound off, any other value turns the sound on. |

```yaml
action: divoom.alarm
data:
  device: YOUR_DIVOOM_DEVICE
  number: 0
  value: '07:30'
  weekday:
    - mon
    - tue
    - wed
    - thu
    - fri
```

#### MODE brightness
Sets the brightness.

| Parameter    | Required | Description |
| ---          | :---:    | --- |
| `brightness` | ✔        | The brightness value between 0 and 100. |

```yaml
action: divoom.brightness
data:
  device: YOUR_DIVOOM_DEVICE
  brightness: 100
```

#### MODE clock
Shows the clock channel. Be aware, that this mode is very limited on older devices like Aurabox, Timebox or Timebox Mini.

| Parameter    | Required | Description |
| ---          | :---:    | --- |
| `clock`      | ✔*       | The style of the clock. Accepts a number starting from 0 up to what the Divoom device supports.<br/> Examples from Pixoo: `0` = Fullscreen, `1` = Rainbow, `2` = Boxed, `3` = Analog square, <br/> `4` = Fullscreen negative, `5` = Analog round, `6` = Widescreen <br/> The MiniToo, Tiivoo 2 and FlowToo ignore it. |
| `clock_id`   | ✔*       | Selects a specific clock by its id. Only the MiniToo, Tiivoo 2 and FlowToo understand it, other devices ignore it. With one of them set up, the UI offers the clocks of the public Divoom catalog, fetched from `app.divoom-gz.com` once per start. Any other id can still be typed in. Example: `848`. |
| `twentyfour` |          | Changes between 12h or 24h format. <br/> `false` = 12h, `true` = 24h. |
| `weather`    |          | Activates or deactivates showing the weather with `true` or `false`. |
| `temp`       |          | Activates or deactivates showing the temperature with `true` or `false`. |
| `calendar`   |          | Activates or deactivates showing the calendar date with `true` or `false`. |
| `color`      |          | The color of the clock. Accepts an array of RGB color values. |
| `hot`        |          | Activates or deactivates showing the slideshow of the best images with `true` or `false`, which is right next to the other boolean-like buttons in the app, but a completely separate command in the protocol |

*) At least one of `clock` and `clock_id` has to be given.

The UI only shows the parameters that fit the configured devices: `clock_id` with a MiniToo, Tiivoo 2 or FlowToo, the others with any other device.

```yaml
action: divoom.clock
data:
  device: YOUR_DIVOOM_DEVICE
  clock: 1
  weather: false
  temp: false
  calendar: true
  color: [250, 0, 0]
```

#### MODE connect
Explicitly connects to your configured Divoom device. Might be useful, if you just want to connect without changing anything. Typically the connection is opened automatically when using any mode.

```yaml
action: divoom.connect
data:
  device: YOUR_DIVOOM_DEVICE
```

#### MODE countdown
Shows the countdown tool.

| Parameter   | Required | Description |
| ---         | :---:    | --- |
| `value`     | ✔        | Controls the start/stop state. <br/> `false` = stop, `true` = start |
| `countdown` |          | The concrete countdown in the format `mm:ss`. <br/> Given as `hh:mm:ss`, the hours are ignored. |

```yaml
action: divoom.countdown
data:
  device: YOUR_DIVOOM_DEVICE
  countdown: '01:30'
  value: true
```

#### MODE datetime
Sets the datetime.

| Parameter | Required | Description |
| ---       | :---:    | --- |
| `value`   |          | The date and time in the typical ISO datetime format. Leave it empty or null to just use the current date and time. |

```yaml
action: divoom.datetime
data:
  device: YOUR_DIVOOM_DEVICE
  value: '2024-12-31 18:30:00'
```

#### MODE design
Shows the design channel.

| Parameter | Required | Description |
| ---       | :---:    | --- |
| `number`  | ✔        | The number of the concrete design. Accepts a number starting from 0 up to what the Divoom device supports.<br/> Examples from Pixoo: `0`-`2` for the designs 1-3 |

```yaml
action: divoom.design
data:
  device: YOUR_DIVOOM_DEVICE
  number: 2
```

#### MODE disconnect
Explicitly disconnects from your configured Divoom device. Might be useful, if you cannot connect with your Phone or other devices. Typically this component leaves the connection open to your Divoom device.

```yaml
action: divoom.disconnect
data:
  device: YOUR_DIVOOM_DEVICE
```

#### MODE effects
Shows the effects channel.

| Parameter | Required | Description |
| ---       | :---:    | --- |
| `number`  | ✔        | The number of the concrete effect. Might differ for some Divoom devices. Look into your phone app and count them. |

```yaml
action: divoom.effects
data:
  device: YOUR_DIVOOM_DEVICE
  number: 2
```

#### MODE equalizer
Starts the music equalizer.

| Parameter        | Required | Description |
| ---              | :---:    | --- |
| `number`         | ✔        | The number of the concrete equalizer. Look into your phone app and count them. |
| `audiomode`      |          | Activates or deactivates the original audio mode with `true` or `false`. |
| `backgroundmode` |          | Activates or deactivates the background audio mode with `true` or `false`. |
| `streammode`     |          | Activates or deactivates the streaming audio mode with `true` or `false`. |

```yaml
action: divoom.equalizer
data:
  device: YOUR_DIVOOM_DEVICE
  number: 2
  audiomode: true
```

#### MODE game
Shows a game. It is theoretically possible to open games, that are not shown in your phone app, but they might not work very well.

| Parameter | Required | Description |
| ---       | :---:    | --- |
| `value`   |          | The number of the concrete game. Depending on your device you may have a different number of games. Look into your phone app and count them. |

```yaml
action: divoom.game
data:
  device: YOUR_DIVOOM_DEVICE
  value: 2
```

#### MODE gamecontrol
Sends controlling commands to the currently open game.

| Parameter | Required | Description |
| ---       | :---:    | --- |
| `value`   | ✔        | `go` = go, <br/> `left` = left, <br/> `right` = right, <br/> `up` = up, <br/> `down` = down, <br/> `ok` = ok |

```yaml
action: divoom.gamecontrol
data:
  device: YOUR_DIVOOM_DEVICE
  value: 'go'
```

#### MODE image
Shows a static or animated image.
Longer animations are thinned out to fit the limits of the device.

| Parameter | Required | Description |
| ---       | :---:    | --- |
| `file`    | ✔        | Specifies the image file relative to the configured media_directory, that will be displayed. |
| `time`    |          | The time in milliseconds between each frame. Defaults to timing of the GIF if omitted. |

```yaml
action: divoom.image
data:
  device: YOUR_DIVOOM_DEVICE
  file: 'ha16.gif'
```

#### MODE keyboard
Controls the keyboard LEDs specifically on the Ditoo.

| Parameter | Required | Description |
| ---       | :---:    | --- |
| `value`   | ✔        | Changes the keyboard LED effect. <br/> `previous` = previous effect, <br/> `toggle` = toggle on/off, <br/> `next` = next effect |

```yaml
action: divoom.keyboard
data:
  device: YOUR_DIVOOM_DEVICE
  value: 'next'
```

#### MODE light
Shows the light channel. Be aware, that this mode is very limited on the Aurabox, because it only supports 8 colors.

| Parameter    | Required | Description |
| ---          | :---:    | --- |
| `brightness` | ✔        | The brightness value between 0 and 100. |
| `color`      |          | The color of the light. Accepts an array of RGB color values. Leave it empty to fade through the colors. |
| `effect`     |          | The light effect between 0 and 4. 0 shows a fixed color, while 1 to 4 are animations. |

```yaml
action: divoom.light
data:
  device: YOUR_DIVOOM_DEVICE
  brightness: 75
  color: [250, 0, 0]
```

#### MODE lyrics
Shows the lyrics channel. Might not be supported by every Divoom device.

| Parameter    | Required | Description |
| ---          | :---:    | --- |
| `effect`     |          | The text effect of the lyrics, from `0` to `5`. Only the MiniToo and Tiivoo 2 understand it. |
| `background` |          | The background of the lyrics, from `0` to `20`. Only the MiniToo and Tiivoo 2 understand it. |

```yaml
action: divoom.lyrics
data:
  device: YOUR_DIVOOM_DEVICE
```

#### MODE memorial
Sets a memorial (reminder).

| Parameter | Required | Description |
| ---       | :---:    | --- |
| `number`  |          | The concrete slot for the memorial. For the actual amount of slots you might have to look into the phone app. |
| `value`   |          | The date and time in the typical ISO datetime format (year will be ignored). Leave it empty to clear the slot. |
| `text`    |          | Specifies the name of your memorial, as it will appear in the phone app (default: Home Assistant). Limited to 16 characters. |

```yaml
action: divoom.memorial
data:
  device: YOUR_DIVOOM_DEVICE
  number: 0
  value: '2000-12-31 00:00:00'
  text: 'Happy New Year!'
```

#### MODE noise
Shows the noise meter.

| Parameter | Required | Description |
| ---       | :---:    | --- |
| `value`   | ✔        | Controls the start/stop state. <br/> `false` = stop, `true` = start |

```yaml
action: divoom.noise
data:
  device: YOUR_DIVOOM_DEVICE
  value: true
```

#### MODE off
Turn the display off, by setting the pixels to black, the brightness to 0 and also switching a specific `power`-flag to 0.

```yaml
action: divoom.off
data:
  device: YOUR_DIVOOM_DEVICE
```

#### MODE on
Turn the display on, by setting the pixels to black, the brightness to 100 and also switching a specific `power`-flag to 1.
Because of the pixels still being black and no automatic way to go back to the previous shown mode, you should send another command (like MODE `clock`) afterwards.

```yaml
action: divoom.on
data:
  device: YOUR_DIVOOM_DEVICE
```

#### MODE playstate
Controls the music that is currently played. Only supported by Divoom devices with audio features.

| Parameter | Required | Description |
| ---       | :---:    | --- |
| `value`   | ✔        | Plays, pauses or changes the track. <br/> `previous`, `pause`, `play`, `next` |

```yaml
action: divoom.playstate
data:
  device: YOUR_DIVOOM_DEVICE
  value: 'next'
```

#### MODE radio
Shows and plays the radio channel, or switches to another audio source. Only supported by Divoom devices with audio features.

| Parameter   | Required | Description |
| ---         | :---:    | --- |
| `value`     | ✔        | The audio source to switch to. <br/> `bluetooth`, `fm`, `linein`, `sdcard`, `usb` |
| `frequency` |          | The radio frequency to set. Only used when switching to `fm` and if it's supported. |

```yaml
action: divoom.radio
data:
  device: YOUR_DIVOOM_DEVICE
  value: 'fm'
  frequency: 100.3
```

#### MODE raw
Sends raw data to the Divoom device. Might be useful, if there is something wrong or not supported by the other modes.

| Parameter | Required | Description |
| ---       | :---:    | --- |
| `raw`     | ✔        | The bytes to send. |

```yaml
action: divoom.raw
data:
  device: YOUR_DIVOOM_DEVICE
  raw: [0x74, 0x64]
```

#### MODE scoreboard
Shows the scoreboard channel or tool.

| Parameter | Required | Description |
| ---       | :---:    | --- |
| `player1` |          | The score of player one to show. |
| `player2` |          | The score of player two to show. |

```yaml
action: divoom.scoreboard
data:
  device: YOUR_DIVOOM_DEVICE
  player1: 2
  player2: 1
```

#### MODE signal
Shows the signal channel specifically on the Backpack.
It shows traffic signals, like a turn signal.

| Parameter | Required | Description |
| ---       | :---:    | --- |
| `number`  | ✔        | The number of the concrete signal. Look into your phone app and count them. |

```yaml
action: divoom.signal
data:
  device: YOUR_DIVOOM_DEVICE
  number: 2
```

#### MODE sleep
Shows the sleep mode, which plays soothing sounds, optionally with a timer and light.

| Parameter    | Required | Description |
| ---          | :---:    | --- |
| `value`      | ✔        | Controls the start/stop state. <br/> `false` = stop, `true` = start |
| `time`       |          | The time in minutes after which to stop the sleep mode. Defaults to `120` when not provided. |
| `sleepmode`  |          | The sound effect to play. Check in the app how many options are available. Accepts a number. |
| `frequency`  |          | The radio frequency to set. |
| `volume`     |          | The volume value between 0 and 100. |
| `color`      |          | The color of the display. Accepts an array of RGB color values. |
| `brightness` |          | The brightness value between 0 and 100. |
| `volume1` … `volume8` | | The volume of each of the eight white noise sounds between 0 and 100. Only the MiniToo and Tiivoo 2 understand them, other devices ignore them. A sound without its own volume stays off, except the one `sleepmode` picks, which gets `volume`. |

```yaml
action: divoom.sleep
data:
  device: YOUR_DIVOOM_DEVICE
  value: true
  time: 30
  sleepmode: 4
  volume: 10
  color: [255, 255, 0]
  brightness: 50
```

#### MODE store
Stores images in a slot of the device, which keeps them across power cuts. The images are joined into one animation in the given order. Show the slot afterwards with [MODE design](#mode-design) and the same number. The devices have three slots each (`0`-`2`, the Custom 1-3 of the Divoom app), only the Aurabox, Timebox and Timebox Mini don't support it. Storing takes about a second per image, showing the slot is only two short commands.

The MiniToo, Tiivoo 2 and FlowToo store on a custom page of the Divoom app instead: each image becomes its own item, and the device plays the items in turn. `number` is the page, `0` for Custom 1 and `1` for Custom 2 (not on the Tiivoo 2). Storing again replaces the items in place and removes any left over. Show the page with [MODE clock](#mode-clock) and `clock_id` `984` (Custom 1) or `986` (Custom 2).

| Parameter | Required | Description |
| ---       | :---:    | --- |
| `file`    | ✔        | The image files, relative to the media directory. Accepts a list or a single file. |
| `number`  | ✔        | The slot to store in, starting from 0. |
| `time`    |          | The time in milliseconds between each frame. Defaults to the timing of the GIF. |

```yaml
action: divoom.store
data:
  device: YOUR_DIVOOM_DEVICE
  file:
    - ha32.gif
    - smiley32.gif
  number: 0
```

#### MODE temperature
Shows the temperature channel. Be aware, that this mode is only supported by the Aurabox, the Timebox and the Timebox Mini.

| Parameter | Required | Description |
| ---       | :---:    | --- |
| `value`   | ✔        | Changes between °C or °F unit. |
| `color`   |          | The color of the temperature. Accepts an array of RGB color values. |

```yaml
action: divoom.temperature
data:
  device: YOUR_DIVOOM_DEVICE
  value: '°C'
  color: [250, 0, 0]
```

#### MODE text
Shows scrolling or static text, up to 255 characters. It comes in three variants:

* **Marquee:** The Pixoo, Pixoo Max, Backpack, Ditoo, Ditoo Mic, Timoo, Tivoo and Timebox Evo scroll the text on their own, like the LED editor of the phone app. The text keeps scrolling however long it is, over a background color or a background file.
* **Classic:** The integration renders the text into an animation, with your choice of font, size and colors, on every device. Font can be any TrueType or OpenType font installed on the system or placed into the `fonts`-folder. The following fonts are included: `arcade.ttf`, `arial.ttf`, `divoom.ttf`, `impact.ttf` and `pixelpowerline.ttf`. Be aware, that a longer text or wide font might not fit into the device's frame limit and then scrolls in bigger steps. The MiniToo, Tiivoo 2 and FlowToo show text as a still image instead, and scroll it vertically if it does not fit the screen.

* **Static:** With `static: true` the text stands still on every device. It is wrapped at spaces and centered, at the largest size that fills the screen of the device. Without a `font` it uses a built-in 3x5 pixel font, drawn with thin 1 pixel wide strokes at every size, or with `bold: true` with the font pixels scaled into blocks. With a `font` it uses `size` or the largest size that fits. Text that does not fit even at the smallest size gets cut off.

The devices with marquee use it, unless one of the classic parameters `font` or `size` is given. All other devices always show the classic text. To keep the classic text on a device with marquee, set `size` to the screen size of the device, which is its default anyway.

| Parameter          | Required | Description |
| ---                | :---:    | --- |
| `text`             | ✔        | The text that will be shown. Limited to 255 characters. |
| `speed`            |          | The speed of the text, from `1` to `30`. Defaults to `15` for the marquee. For the classic text it sets the time per frame to 1000 / speed milliseconds. |
| `time`             |          | The time in milliseconds between each frame of the classic text or of the background file. For the classic text it overrides the speed and defaults to 50ms per frame. The background file defaults to the timing of the GIF, with at least 60ms per frame. |
| `foreground_color` |          | The color of the text alone. Accepts an array of RGB color values. Defaults to the inverted background color, over a background file pixel by pixel. |
| `background_color` |          | The color of the background alone. Accepts an array of RGB color values. Defaults to black. |
| `font`             |          | Classic only. The font name or filename of the font that should be used. Defaults to a generic font. |
| `size`             |          | Classic only. The font size in pixels. Defaults to the screen size of the device. |
| `static`           |          | Shows the text standing still and filling the screen instead of scrolling. Defaults to `false`. |
| `bold`             |          | Static only. Scales the pixels of the built-in font into blocks instead of keeping the strokes 1 pixel wide. Defaults to `false`. |
| `file`             |          | Marquee only. A static or animated image behind the text, relative to the configured media_directory, in place of the background color. It is always shown in 16x16 with up to 127 colors over all its frames. An animation keeps streaming until the device gets another action than `brightness`, so it stops when the connection ends. |

`file` does not go together with a classic parameter or `static`, the action rejects that, and neither does `bold` without `static`. The notify service shows the classic text then and ignores the `file`, as it does on devices without marquee. The UI only shows `file` with a device with marquee configured.

```yaml
action: divoom.text
data:
  device: YOUR_DIVOOM_DEVICE
  text: 'Hi Divoom'
  speed: 20
  file: 'ha16.gif'
```

```yaml
action: divoom.text
data:
  device: YOUR_DIVOOM_DEVICE
  text: 'Hi Divoom'
  font: 'divoom.ttf'
  foreground_color: [250, 0, 0]
  background_color: [0, 0, 0]
```

```yaml
action: divoom.text
data:
  device: YOUR_DIVOOM_DEVICE
  text: '45.5'
  static: true
```

#### MODE timer
Shows the timer tool.

| Parameter | Required | Description |
| ---       | :---:    | --- |
| `value`   | ✔        | Starts, pauses or resets the timer. <br/> `pause`, `start`, `reset` <br/> `false` or `0` for pause, `true` or `1` for start and `2` for reset are accepted as well. |

```yaml
action: divoom.timer
data:
  device: YOUR_DIVOOM_DEVICE
  value: 'start'
```

#### MODE visualization
Shows the visualization channel. The Divoom Backpack does not support this mode, because it has no microphone. Use the `signal` mode there instead.

| Parameter          | Required | Description |
| ---                | :---:    | --- |
| `number`           | ✔        | The number of the concrete visualization. Might differ for some Divoom devices. Look into your phone app and count them. |
| `foreground_color` |          | The color of the foreground alone. Accepts an array of RGB color values. Only supported by the oldest devices. |
| `background_color` |          | The color of the background alone. Accepts an array of RGB color values. Only supported by the oldest devices. |

```yaml
action: divoom.visualization
data:
  device: YOUR_DIVOOM_DEVICE
  number: 2
  foreground_color: [250, 0, 0]
  background_color: [0, 0, 0]
```

#### MODE volume
Sets the volume. Only supported by Divoom devices with audio features.

| Parameter | Required | Description |
| ---       | :---:    | --- |
| `volume`  | ✔        | The volume value between 0 and 100. |

```yaml
action: divoom.volume
data:
  device: YOUR_DIVOOM_DEVICE
  volume: 75
```

#### MODE weather
Sets the weather.

| Parameter | Required | Description |
| ---       | :---:    | --- |
| `value`   | ✔        | The temperature in degree, optionally including the temperature type for celsius or fahrenheit as `°C` or `°F`. |
| `unit`    |          | The temperature type for celsius or fahrenheit as `°C` or `°F`. Takes precedence over the type given in `value`. Without any type the device keeps its current one. |
| `weather` |          | The actual type of the weather. <br/> `1` = clear, `2` = few clouds, `3` = scattered clouds, `4` = overcast, `5` = shower, `6` = rain, `7` = thunderstorm, `8` = snow, `9` = fog. <br/> `10` to `18` are the same at night. <br/> The Home Assistant weather states (`sunny`, `rainy`, `partlycloudy`, ...) are accepted as well. |

```yaml
action: divoom.weather
data:
  device: YOUR_DIVOOM_DEVICE
  value: '25°C'
  weather: 6
```

### Legacy: Notify Service

Before the actions existed, everything went through a notify service named after your device.
It still works, so existing automations and scripts keep running unchanged. It is marked deprecated,
because Home Assistant is phasing legacy notify services out, and will go away once Home Assistant
removes them. It is also the only way to control a device from the [Manual Configuration](#manual-configuration),
because such a device has no config entry to pick.

The parameters are the same ones documented for each mode above, only the wrapping differs: the
mode moves into `message` and the parameters move into a nested `data`.

```yaml
action: notify.NOTIFIER_NAME
data:
  message: "MODE"
  data:
    parameter: value
```

There is also an older style, where the message is left empty and the mode is passed in through
the service data as well. It is still supported, but no longer the preferred way.

```yaml
action: notify.NOTIFIER_NAME
data:
  message: ""
  data:
    mode: "MODE"
    parameter: value
```

A few more differences to the actions:

* The notify service additionally accepts some alternative spellings: `number` or `value` instead
  of `brightness` and `volume`, and the combined `color: [[foreground], [background]]` instead of
  `foreground_color` and `background_color`.
* Where the actions want a word, it also takes the raw protocol number: `-1`, `0` or `1` for the
  keyboard effect, `0` to `5` for the game control and `0` or `1` instead of `°C` or `°F`.
* It does not validate your parameters. A value out of range is passed to the device as it is.
* A mode your device does not support only produces a warning in the log. It does not fail, so an
  automation using it just carries on.

#### YAML vs UI

Modern:
```yaml
action: notify.divoom_pixoo
data:
  message: "brightness"
  data:
    brightness: 75
```

Classic:
```yaml
action: notify.divoom_pixoo
data:
  message: ""
  data:
    mode: "brightness"
    brightness: 75
```

UI: \
![screenshot](https://github.com/d03n3rfr1tz3/hass-divoom/assets/1483070/f5ec0e0e-183b-4ba9-956f-21aa67bcc9c1)

### Examples per Device
You can find more examples for each mode and all supported devices in separate files: \
Examples for Aurabox: [devices/aurabox.txt](https://github.com/d03n3rfr1tz3/hass-divoom/blob/main/custom_components/divoom/devices/aurabox.txt) \
Examples for Backpack: [devices/backpack.txt](https://github.com/d03n3rfr1tz3/hass-divoom/blob/main/custom_components/divoom/devices/backpack.txt) \
Examples for Ditoo: [devices/ditoo.txt](https://github.com/d03n3rfr1tz3/hass-divoom/blob/main/custom_components/divoom/devices/ditoo.txt) \
Examples for Ditoo Mic: [devices/ditoomic.txt](https://github.com/d03n3rfr1tz3/hass-divoom/blob/main/custom_components/divoom/devices/ditoomic.txt) \
Examples for FlowToo: [devices/flowtoo.txt](https://github.com/d03n3rfr1tz3/hass-divoom/blob/main/custom_components/divoom/devices/flowtoo.txt) \
Examples for MiniToo: [devices/minitoo.txt](https://github.com/d03n3rfr1tz3/hass-divoom/blob/main/custom_components/divoom/devices/minitoo.txt) \
Examples for Pixoo: [devices/pixoo.txt](https://github.com/d03n3rfr1tz3/hass-divoom/blob/main/custom_components/divoom/devices/pixoo.txt) \
Examples for Pixoo Max: [devices/pixoomax.txt](https://github.com/d03n3rfr1tz3/hass-divoom/blob/main/custom_components/divoom/devices/pixoomax.txt) \
Examples for Tiivoo 2: [devices/tiivoo2.txt](https://github.com/d03n3rfr1tz3/hass-divoom/blob/main/custom_components/divoom/devices/tiivoo2.txt) \
Examples for Timebox Evo: [devices/timebox.txt](https://github.com/d03n3rfr1tz3/hass-divoom/blob/main/custom_components/divoom/devices/timebox.txt) \
Examples for Timebox and Timebox Mini: [devices/timeboxmini.txt](https://github.com/d03n3rfr1tz3/hass-divoom/blob/main/custom_components/divoom/devices/timeboxmini.txt) \
Examples for Timoo: [devices/timoo.txt](https://github.com/d03n3rfr1tz3/hass-divoom/blob/main/custom_components/divoom/devices/timoo.txt) \
Examples for Tivoo: [devices/tivoo.txt](https://github.com/d03n3rfr1tz3/hass-divoom/blob/main/custom_components/divoom/devices/tivoo.txt) 

## Troubleshooting
### Cannot connect
Make sure, that you at least paired your Home Assistant device once to your Divoom device. Also make sure, that you have the correct MAC address.
Also make sure, that your Phone is not currently connected to your Divoom device, because some don't allow that many connections.

If it seems to connect, but loses connection the moment you use any mode, you might have chosen the wrong port. Try `Auto` first. If you set a
fixed port: On Pixoo and other non-audio devices, it's typically `port: 1`. But on audio devices, like the Timoo, Tivoo or Ditoo, it might be `port: 2`. Timebox and Timebox Mini are also a special case with their `port: 4`.

### GIF does not work

The most common problem is, that the GIF does not have the correct size or format. The Divoom devices (and to some extent my code) are nitpicky in that case. Strangely enough the Divoom app lets you download GIFs, but these are typically in the size of 320x320 and not fitting your device.
Your GIF needs to be exactly the size of your Divoom screen (*16x16* in case of a Pixoo or similar sized device), *non-interlaced* and with a *global color palette*.

I can recommend resizing and converting your GIFs with GIMP. Of course other software might also work, depending on the export/format options. When resizing a GIF downloaded from the Divoom app with GIMP, you better choose no interpolation to not blur your GIF. When exporting with GIMP, make sure to mark the animation checkbox and don't mark the interlace checkbox. For a few more details and an example look into the following comment: https://github.com/d03n3rfr1tz3/hass-divoom/issues/19#issuecomment-1982059358

## Development
### Running Tests
Open a terminal in the repository's root folder before running the commands below.
Requires Python 3.14 or newer, since that's what the Home Assistant version behind
`pytest-homeassistant-custom-component` in `tests/requirements_test.txt` needs.

The second step generates `requirements_ha.txt` from the requirements that Home Assistant pins
for the components this integration imports, taken from the manifests of the installed HA version.

bash/Linux/macOS:
```bash
pip install -r tests/requirements_test.txt
python tests/gen_requirements.py --output requirements_ha.txt
pip install -r requirements_ha.txt
PYTHONPATH=tests pytest tests
```

PowerShell (Windows):
```powershell
pip install -r tests/requirements_test.txt
python tests/gen_requirements.py --output requirements_ha.txt
pip install -r requirements_ha.txt
$env:PYTHONPATH = "tests"
pytest tests
```

## Credits
A lot of the bluetooth communication with the Divoom device is based on gathering information from multiple sources, that already
reverse engineered an older or different Divoom device. Only because of this, I could reverse engineer more commands myself. Therefore
credit goes to the following owners and git repos (you are the heroes here):

https://github.com/RomRider/node-divoom-timebox-evo/ (especially for the [protocol documentation](https://github.com/RomRider/node-divoom-timebox-evo/blob/master/PROTOCOL.md))  
https://github.com/mumpitzstuff/fhem-Divoom  
https://github.com/ScR4tCh/timebox/  
https://bitbucket.org/pjhardy/homeassistant-timebox/src/master/

Also thanks to whoever made the following (official?) documentation of most of the Divoom protocol. Even while it does not have the latest
commands available in the Ditoo, it still helped a lot in refining and completing stuff. \
https://docin.divoom-gz.com/web/#/5/146
