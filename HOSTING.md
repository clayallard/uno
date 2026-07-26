# Hosting Uno for Guests

This guide covers the browser-based **Online with friends** mode: one machine
runs the Uno server, and friends connect to it from their own browsers.

The supported game-night setup is:

```text
friends' browsers  ->  Cloudflare HTTPS quick tunnel  ->  127.0.0.1:<random port>
                                                       Uno web server
```

The Uno server is authoritative for the game and keeps rooms in memory. This
is suitable for a private game night, but it is not a durable public service:
restarting the server ends every room and every round.

## 1. Prepare the machine

Run these commands from the repository directory:

```bash
cd /path/to/uno
uv sync --dev
uv run pytest
```

Replace `/path/to/uno` with the location of your local checkout.

The project requires Python 3.13 or newer and uses `uv` to create and manage
the environment. The test command is optional for every game night, but it is
a useful first check after cloning or updating the project.

You also need `cloudflared` installed on the same machine. The project helper
points to Cloudflare's installation instructions:

<https://developers.cloudflare.com/cloudflare-one/connections/connect-networks/downloads/>

For Ubuntu 24.04, install the stable package with:

```bash
sudo mkdir -p --mode=0755 /usr/share/keyrings
curl -fsSL https://pkg.cloudflare.com/cloudflare-main.gpg \
  | sudo tee /usr/share/keyrings/cloudflare-main.gpg >/dev/null
echo 'deb [signed-by=/usr/share/keyrings/cloudflare-main.gpg] https://pkg.cloudflare.com/cloudflared noble main' \
  | sudo tee /etc/apt/sources.list.d/cloudflared.list
sudo apt-get update
sudo apt-get install cloudflared
```

Verify that the command is available:

```bash
cloudflared version
```

Cloudflare publishes the package-repository commands for other Linux
distributions at <https://pkg.cloudflare.com/>.

You do not need to install Node.js, build the JavaScript client, or configure a
database.

## 2. Start the server and tunnel

There are two ways to start it.

### Easiest: use the game-night helper

From the repository directory:

```bash
./scripts/uno-online
```

The helper starts Uno on `127.0.0.1` using an available local port, starts a
Cloudflare quick tunnel to that address, and prints the local and public URLs.
Keep this terminal open for the whole game. Press `Ctrl+C` when the game night
is over; the helper stops both processes.

If the shell reports that the script is not executable, run this once:

```bash
chmod +x scripts/uno-online
```

On Ubuntu/WSL with a graphical desktop, you can install a clickable launcher
instead:

```bash
./scripts/install-uno-desktop
```

Open **Uno Online** from the desktop or application menu. It opens a terminal
and runs the same helper, so the behavior is identical to
`./scripts/uno-online`. Once the local server is ready, the helper opens
the selected local URL in your browser automatically. The public HTTPS tunnel
URL is printed in the terminal for you to copy and share with guests.

When running under WSL, the installer also creates a Windows `.bat` shortcut
when it can find your Windows Desktop folder.

### Manual: use two terminals

In terminal 1, start the Uno server:

```bash
cd /path/to/uno
uv run uno-web --host 127.0.0.1 --port 8000
```

In terminal 2, start the HTTPS tunnel:

```bash
cd /path/to/uno
cloudflared tunnel --url http://127.0.0.1:8000
```

Cloudflare prints a URL similar to:

```text
https://something-random.trycloudflare.com
```

That HTTPS URL is the address guests should use. Do not send guests
`http://127.0.0.1:8000`; on their computers, `127.0.0.1` means their own
computer, not the host machine.

If port 8000 is already busy, choose another port in both commands:

```bash
# terminal 1
uv run uno-web --host 127.0.0.1 --port 8080

# terminal 2
cloudflared tunnel --url http://127.0.0.1:8080
```

### Optional: the same link every time

A quick tunnel prints a new `trycloudflare.com` address on every run, so guests
need a new link each game night. A *named* tunnel replaces that with a hostname
that never changes, and it does not care which local port the helper picks.

This needs a domain on your Cloudflare account, not just an account: the public
hostname is a DNS record in a zone you control. Cloudflare Registrar sells
domains at cost, around $10 a year for a `.com`, and the tunnel itself is free.

Set it up once, replacing `uno.example.com` with your own hostname:

```bash
cloudflared tunnel login                      # choose your domain when asked
cloudflared tunnel create uno                 # writes ~/.cloudflared/<UUID>.json
cloudflared tunnel route dns uno uno.example.com
```

Then start each game night with:

```bash
UNO_TUNNEL_NAME=uno UNO_PUBLIC_URL=https://uno.example.com ./scripts/uno-online
```

The helper still chooses a free local port and points the named tunnel at it, so
the public hostname stays the same no matter which port is free that evening.
`UNO_PUBLIC_URL` also tells the Uno server which address to show in the browser
as the invite link. From then on `https://uno.example.com` is the only thing you
send, and friends can bookmark it. While the server is stopped, that address
serves a Cloudflare error page instead of the game.

If you want the permanent link to stay private, Cloudflare Access can require a
login or a one-time PIN before the page loads; it is free for a handful of
people.

## 3. Verify the server before inviting people

With the server running, check its health locally. Use the port shown in the
helper's `Uno is running at ...` line:

```bash
# Replace 43127 with the port printed by the helper.
curl http://127.0.0.1:43127/api/health
```

You should receive:

```json
{"status":"ok"}
```

Then open the printed HTTPS tunnel URL in your own browser. For a stronger
check, open the same HTTPS URL in a phone or an incognito window before
inviting everyone. If the page loads and the connection indicator becomes
online, the browser client and tunnel are working.

## 4. Host a room

1. Open the HTTPS URL.
2. Choose **Online with friends**.
3. Copy the **Invite link** at the top of that screen and send it to your
   friends. It is simply the address of this site, so it can go out before any
   room exists.
4. Enter your display name and choose **Host a new room**.
5. Read the six-letter room code shown in the lobby and send that to the same
   people.

The invite link carries no room code and no player token, so it is the code that
guards the table: anyone who has the code can attempt to join that room. Send
the code only to the people you want in the game.

Several rooms can be open at the same time. Every group that hosts gets its own
code, and their rounds run independently on the one server, so a second table
does not disturb the first.

## 5. Have guests join

Each guest should:

1. Open the invite link. It shows the same main menu the host sees, including
   **New game** for a solo round against bots.
2. Choose **Online with friends**.
3. Enter the six-letter room code for the lobby they were invited to.
4. Enter a display name and choose **Join room**.
5. Optionally select **Join as a spectator** if they want to watch first.

A room supports up to ten playing seats. At least two playing seats are
required to start a round; those seats may all be bots if the humans choose to
spectate. Spectators begin with the neutral table view, but the
**Perspective** selector lets them inspect any player's hand in the read-only
view. A person joining after a round has started is automatically placed in
spectator mode; after the round finishes, **Join next round** lets them claim an
open playing seat.

The browser remembers each player's room token, so refreshing normally resumes
that player's room session while the server is still running. A player should
use the same browser profile when reconnecting.

## 6. Configure and start the round

The host controls the lobby:

- Reorder human players with the up/down controls.
- Add or remove bot seats if you want a mixed table, or let the humans sit out
  and watch a bot-only table.
- Choose **Random starting seat** to rotate the lobby order each round, or
  **Fixed lobby order** to keep the first lobby seat first.
- Choose **Casual** or **King of the Hill** match mode. In King of the Hill,
  choose **Rotation** for a fixed crown order, or **Winner takes the crown**
  to start without a king and crown/score each round winner.
- Choose the **House** or **Official** rule preset.
- Open **Advanced options** to change the deck, deck count, draw stacking,
  Wild Draw Four legality, and draw behavior.
- Choose **Start the round** once at least two playing seats are ready. The
  host also decides when each next round/rematch begins.

During the round, each player sees their own hand and public table
information. The server keeps hidden hands authoritative and broadcasts fresh
per-player views over WebSockets. Players only get legal actions for their own
turn.

When the round ends, the host can start **Play again** / a rematch from the
finished-room screen. The lobby and room code can be reused for additional
rounds.

## 7. Important operating rules

Keep these constraints in mind when hosting:

- Keep the Uno server bound to `127.0.0.1`. The tunnel can reach it locally;
  there is no reason to expose the Python process directly on the network.
- Run exactly one Uvicorn worker. Do not add `--workers` or place the app
  behind multiple worker processes. Rooms, hidden game state, and WebSocket
  connections are process-local.
- Do not use `--reload` for a live game. A reload can restart the process and
  destroy the rooms.
- Keep both the Uno server and tunnel running. Stopping either one disconnects
  guests; stopping the server ends the rooms.
- The quick-tunnel URL changes when a new tunnel is started. Send the newly
  printed URL each time, or set up the named tunnel above to keep one address.
- Rooms are in-memory only. There are no accounts, durable saves, or room
  recovery after a process restart.
- A room is removed after it has been abandoned for about 15 minutes or idle
  for about two hours. A host who leaves closes the room for everyone.
- The implementation currently limits the process to 20 rooms and 200 live
  WebSocket connections; a table can have at most ten playing seats. One person
  may open up to five rooms in a burst before the rate limiter slows them down.

For a private game night, the HTTPS tunnel URL plus the room code is the
intended access control. Cloudflare describes Quick Tunnels as testing and
development infrastructure with no uptime guarantee; this project does not
provide user accounts or a production-grade public matchmaking service, so do
not use this setup for sensitive data or an unattended public deployment.

## 8. Shut everything down

With `./scripts/uno-online`, press `Ctrl+C` once in the helper's terminal.

With the manual setup, press `Ctrl+C` in the Cloudflare terminal and in the
Uno server terminal. Tell guests the room is closed; a later server restart
will create a fresh set of rooms and a fresh tunnel URL.

## Troubleshooting

### The local health check fails

The server is not listening, or the selected port is wrong. Start it again and
make sure the tunnel targets the same port. If necessary, use another port as
shown above.

### The page works for the host but not for guests

Confirm that guests are using the printed `https://...trycloudflare.com` URL,
not `localhost` or `127.0.0.1`. Also confirm that the Cloudflare terminal is
still running.

### Guests see a disconnected or stale room

Have them refresh the page in the same browser profile. If the server was
restarted, the old room no longer exists and the host must create a new room
and send the new code.

### A guest cannot join

Check the six-letter code carefully. A player cannot join a live round as a
player; they must wait for the next lobby or join as a spectator. A full room
also needs an open seat before another player can join.

### The tunnel command is missing

Install `cloudflared` using Cloudflare's official instructions, then rerun the
manual tunnel command or `./scripts/uno-online`.
