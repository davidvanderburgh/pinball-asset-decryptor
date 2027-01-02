# Score relay for Stern Spike 1, Stern SAM and Stern Whitestar

These machines have no networking, so they cannot reach your server by themselves. After each game the machine sends the
scores out of a serial port as one line of text. A small board or a computer listens to that line and posts it to your
server.

    Spike 1: machine USB port -> FT232R adapter -> ESP32, ESP8266, Raspberry Pi or PC -> your network -> your server
    SAM:     CPU board J4 -> level converter -> ESP32, ESP8266 or Raspberry Pi -> your network -> your server
             CPU board J4 -> USB to RS-232 adapter -> PC -> your network -> your server
    Whitestar: driver board J3 pin 11 -> two resistors -> ESP32, ESP8266 or Raspberry Pi -> your network -> your server
               driver board J3 pin 11 -> 5 V USB serial adapter -> PC -> your network -> your server

The parts and the wiring are different for the three. The rest is the same.

## Parts and wiring: Stern SAM

- **The plug is J4, marked SERIAL A,** on the CPU board in the backbox. It has 9 pins. Only two are used: **pin 3**
  sends the scores and **pin 5** is GND. Leave pin 2 and the others unconnected.
- **For an ESP32, an ESP8266 or a Raspberry Pi:** a MAX3232 level converter board, powered with 3.3 V. J4 carries
  RS-232, which is far more than 3.3 V. **Never wire J4 straight to the board: it can damage it.**
- **For a PC:** a USB to RS-232 adapter with a 9-pin plug, and no level converter.

Switch the machine off first.

| J4 | Level converter, RS-232 side | Level converter, 3.3 V side | ESP32 | ESP8266 | Raspberry Pi |
|---|---|---|---|---|---|
| Pin 3 | RX (R1IN) | RX out (R1OUT) | GPIO 16 | GPIO 13 (marked D7) | GPIO 15 (pin 10) |
| Pin 5 | GND | GND | GND | GND | GND (pin 6) |

The converter's VCC goes to the board's 3.3 V pin (Raspberry Pi: pin 1). Some converter boards name the two sides
differently: the scores go into the RS-232 receive pin and come out of the matching 3.3 V pin.

On a PC, J4 pin 3 goes to pin 2 of the adapter's plug, and pin 5 to pin 5.

Power the ESP32, the ESP8266 or the Pi from its own USB supply, not from the machine. Go on with the steps for your
board below.

## Parts and wiring: Stern Whitestar

These are Stern's games from 1999 to 2006, like The Lord of the Rings and Terminator 3. They have no serial plug. The
score feed turns an unused pin of the I/O power driver board into one.

- **The chip:** Write makes a new file for the CPU chip, U210. Burn it to a 1 Mbit EPROM (27C010 or 27C1001) and fit it
  in U210 on the CPU/Sound board. Keep the original chip.
- **The pin is J3 pin 11** on the I/O power driver board in the backbox. J3 is the 12-pin AUXILIARY IN connector. It is
  empty on most machines.
- **If anything is plugged into J3, do not use the score feed on that machine.** Some UK machines drive a coil from this
  pin, and the ToPS tournament kit uses it too.
- **GND** is the test loop marked GND near connector CN7 on the CPU/Sound board.
- **For an ESP32, an ESP8266 or a Raspberry Pi:** a 1 kOhm and a 2 kOhm resistor. The pin gives 5 V, and the two resistors
  bring it down to 3.3 V. **Never wire J3 straight to the board: it can damage it.**
- **For a PC:** a USB serial adapter for 5 V (TTL), like an FT232R set to 5 V. Not an RS-232 adapter.

Switch the machine off first.

| From | To |
|---|---|
| J3 pin 11 | one end of the 1 kOhm resistor |
| other end of the 1 kOhm resistor | ESP32 GPIO 16, ESP8266 GPIO 13 (marked D7) or Raspberry Pi GPIO 15 (pin 10) |
| the same GPIO pin | one end of the 2 kOhm resistor |
| other end of the 2 kOhm resistor | GND |
| GND loop on the CPU/Sound board | GND of the ESP32, the ESP8266 or the Raspberry Pi (pin 6) |

### The two resistors, step by step: ESP8266 example

The pin gives 5 V and the ESP8266 takes 3.3 V. The two resistors in a row share the 5 V between them. The ESP8266 is
connected at the joint between them, where 5 V x 2 / (1 + 2) = 3.3 V is left.

    J3 pin 11 ----[ 1 kOhm ]----+---- D7 (GPIO 13) of the ESP8266
                                |
                            [ 2 kOhm ]
                                |
    GND loop -------------------+---- G (GND) of the ESP8266

On a breadboard it takes three rows:

1. **Row 1:** the wire from J3 pin 11, and one leg of the 1 kOhm resistor.
2. **Row 2, the joint:** the other leg of the 1 kOhm resistor, one leg of the 2 kOhm resistor, and the wire to D7.
3. **Row 3:** the other leg of the 2 kOhm resistor, the wire from the GND loop, and the wire to G of the ESP8266.

- **Which resistor is which:** 1 kOhm is brown, black, red. 2 kOhm is red, black, red. With five bands, 1 kOhm is brown,
  black, black, brown and 2 kOhm is red, black, black, brown. The last band is the tolerance. 1/4 W is enough.
- **No 2 kOhm resistor?** Use two of 1 kOhm, one after the other.
- **The direction does not matter.** A resistor works either way round.
- **Do not swap the two.** D7 then gets only 1.7 V and no scores arrive.
- **Do not leave out the 2 kOhm resistor or its GND wire.** D7 then gets the full 5 V, which can damage the ESP8266.

An ESP32 is wired the same way, with GPIO 16 in place of D7. A Raspberry Pi uses GPIO 15 (pin 10).

**Measure before you connect D7.** Leave the wire to D7 off, switch the machine on and measure between the joint and GND.
It must show about 3.3 V while no game is played. At 5 V, the 2 kOhm resistor or its GND wire is missing. Switch the
machine off, then connect D7.

On a PC, J3 pin 11 goes to RX of the adapter and the GND loop to its GND. No resistors are needed.

Connect nothing else to J3. Power the ESP32, the ESP8266 or the Pi from its own USB supply, not from the machine. Go on
with the steps for your board below.

## Parts: Stern Spike 1

- **A USB serial adapter with an FT232R chip**, set to 3.3 V. The machine only knows this chip and the FT2232.
  Adapters with a CP2102, CH340, PL2303 or FT231X do not work.
- **One of these to listen:** an ESP32 board, an ESP8266 board (NodeMCU, D1 mini, or another with an ESP-12F on it), a
  Raspberry Pi, or a PC with a second USB serial adapter (any chip).

A Wi-Fi stick or a USB network adapter in the machine does not work.

## Wiring: Stern Spike 1

Switch the machine off first. Set the adapter to 3.3 V before you connect it: 5 V can damage the board.

| FT232R adapter | ESP32 | ESP8266 | Raspberry Pi | Second adapter on a PC |
|---|---|---|---|---|
| TX | GPIO 16 | GPIO 13 (marked D7) | GPIO 15 (pin 10) | RX |
| GND | GND | GND | GND (pin 6) | GND |

That is all the scores need. Power the ESP32, the ESP8266 or the Pi from its own USB supply. Plug the adapter into one of the machine's
USB ports.

### One more wire, for names and handicaps

With this wire the machine also hears who is playing. It shows the names you picked on the app's phone page, and your
own modes get easier or harder for each player. Skip it if you only want the scores.

| FT232R adapter | ESP32 | ESP8266 | Raspberry Pi | Second adapter on a PC |
|---|---|---|---|---|
| RX | GPIO 17 | GPIO 15 (marked D8) | GPIO 14 (pin 8) | TX |

- Set a second adapter to 3.3 V too.
- Tick **Also during the game** under Score feed in the app, and write the card again. Names travel only during a game.
- `URL` must be the app's own address. **Send scores here** on the app's Phone page fills it in. Keep the app open.
- For handicaps, tick **Handicap** on the app's Play options tab before you write the card.

## ESP32

1. Put MicroPython on the board (micropython.org has the download and the steps for each board).
2. Open `score_relay.py` and fill in `WIFI_NAME` and `WIFI_PASSWORD`. Use a 2.4 GHz network. Check that `URL` is your
   server's address.
3. If your board has no GPIO 16 free, pick another pin and set `RX_PIN` to it. `TX_PIN` is the same for GPIO 17.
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
its `names` lists everyone's initials. On Spike 1, SAM and Whitestar, the machine asks "Send scores?" first, and none of
these are sent when the players pick No or nobody answers. On SAM and Whitestar, a player who typed nothing has the letter
the page opens on, like "A".

With **Also during the game** ticked in the app, the machine also sends a line when a game starts and ends, when one of
your own modes starts and ends, and every 2 seconds while the scores change. Each has an `event`: `game_start`,
`mode_start`, `mode_result`, `mode_end`, `score` or `game_end`. The relay tries each of these once and does not keep them.

## If no scores arrive

The relay prints what it does. On an ESP32, Thonny shows it. An ESP8266 shows it with its blue light.

- **Nothing after a game:** check that the machine's data wire goes to the listening side's RX, and that both GNDs are
  connected. On Spike 1, check the adapter's chip. On SAM, check that the wire is on J4 pin 3.
  On Whitestar, check that the new chip is in U210 and the wire is on J3 pin 11.
- **"ignored a line that is not a whole report":** a loose wire, or a different speed. `BAUD` in
  `score_relay.py` must be 115200 for Spike 1 and 57600 for SAM and Whitestar. The app fills it in when it saves the program.
- **Scores arrive but no names show:** check the extra wire, that **Also during the game** is ticked, and that the names
  were picked before the game. A line from the machine has `"hears": "names"` or `"hears": "levels"` once the wire works.
- **"not sent":** the server is off, or `URL` is wrong.
