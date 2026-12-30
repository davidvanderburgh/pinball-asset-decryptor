# Score relay for Stern Spike 1

A Spike 1 machine has no networking, so it cannot reach your server by itself. After each game it sends the scores out
of a USB serial adapter as one line of text. A small board or a computer listens to that line and posts it to your
server.

    machine USB port -> FT232R adapter -> ESP32, ESP8266, Raspberry Pi or PC -> your network -> your server

## Parts

- **A USB serial adapter with an FT232R chip**, set to 3.3 V. The machine only knows this chip and the FT2232.
  Adapters with a CP2102, CH340, PL2303 or FT231X do not work.
- **One of these to listen:** an ESP32 board, an ESP8266 board (NodeMCU, D1 mini, or another with an ESP-12F on it), a
  Raspberry Pi, or a PC with a second USB serial adapter (any chip).

A Wi-Fi stick or a USB network adapter in the machine does not work.

## Wiring

Switch the machine off first. Set the adapter to 3.3 V before you connect it: 5 V can damage the board.

| FT232R adapter | ESP32 | ESP8266 | Raspberry Pi | Second adapter on a PC |
|---|---|---|---|---|
| TX | GPIO 16 | GPIO 13 (marked D7) | GPIO 15 (pin 10) | RX |
| GND | GND | GND | GND (pin 6) | GND |

Connect nothing else. Power the ESP32, the ESP8266 or the Pi from its own USB supply. Plug the adapter into one of the machine's
USB ports.

## ESP32

1. Put MicroPython on the board (micropython.org has the download and the steps for each board).
2. Open `score_relay.py` and fill in `WIFI_NAME` and `WIFI_PASSWORD`. Use a 2.4 GHz network. Check that `URL` is your
   server's address.
3. If your board has no GPIO 16 free, pick another pin and set `RX_PIN` to it.
4. Save the file on the board as `main.py`, for example with Thonny. It starts whenever the board gets power.

The Wi-Fi password is only in this file and on the board.

## ESP8266

Follow the ESP32 steps, with these differences:

- `RX_PIN` is not used. The board always listens on GPIO 13 (D7).
- Five seconds after the program starts, Thonny loses the board. To change the program later, press the board's reset
  button, then Stop in Thonny within those five seconds.
- The board's blue light shows how it goes. **Lit:** on the Wi-Fi, and nothing waits to be sent. **Blinking:** it is
  not on the Wi-Fi, or your server has not taken a report yet.
- A bare ESP-12F module needs a 3.3 V supply and a way to load MicroPython. A board with a USB plug has both.

## Raspberry Pi or PC

1. Open `score_relay.py` and check `URL`. Set `PORT` to the serial port.
   - Raspberry Pi: `/dev/serial0`. In `raspi-config`, turn the serial port on and the login shell on it off.
   - Windows: `COM3` or similar, as Device Manager shows it. Run `pip install pyserial` once.
2. Run `python3 score_relay.py` and leave it running.

## What your server gets

One HTTP POST per game with the JSON the machine sent. Answer with any 2xx status. The relay keeps the last 20 reports
and tries every 10 seconds until your server takes them. A game ended by holding the Start button is not sent.

With **Ask players for their initials** ticked in the app, a game sends one POST per player, then the one for the whole
game. A player's has `"event": "player_score"`, `player`, `score` and `initials`. The whole game's has no `event`, and
its `names` lists everyone's initials. When the players pick No, nothing is sent.

With **Also during the game** ticked in the app, the machine also sends a line when a game starts and ends, when one of
your own modes starts and ends, and every 2 seconds while the scores change. Each has an `event`: `game_start`,
`mode_start`, `mode_result`, `mode_end`, `score` or `game_end`. The relay tries each of these once and does not keep them.

## If no scores arrive

The relay prints what it does. On an ESP32, Thonny shows it. An ESP8266 shows it with its blue light.

- **Nothing after a game:** check the adapter's chip, that TX goes to the listening side's RX, and that both GNDs are
  connected.
- **"ignored a line that is not a whole report":** a loose wire, or a different speed. It must be 115200.
- **"not sent":** the server is off, or `URL` is wrong.
