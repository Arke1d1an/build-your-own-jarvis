#!/usr/bin/env python3
"""Random names for the trading room and its agents, "inspired by" a movie without using its characters' names.
  names.py room  [movie]        -> one room name
  names.py crew N [movie]       -> N agent names, one per line
Known movies get a themed word pool (moods, places, gadgets: never character names). Any other title is mixed
into a general pool, so a typed title still flavours the names. After install, the trading room page can also ask
the local AI for more (it is told the same rule). Names are random each time."""
import random, re, sys

GENERIC_A = ["Silver", "Night", "Iron", "Quiet", "North", "Amber", "Glass", "Echo", "Velvet", "Cobalt", "Copper", "Solar"]
GENERIC_B = ["Fox", "Signal", "Ledger", "Harbor", "Comet", "Lantern", "Falcon", "Compass", "Anchor", "Circuit", "Atlas", "Wren"]
ROOMS = ["The Vault", "Trading Floor", "The War Room", "Signal House", "The Bridge", "Ledger Hall", "The Observatory"]

# theme pools: words that evoke the film's world. Character names and trademarks are deliberately left out.
THEMES = {
    r"matrix": (["Redpill", "Glitch", "Kernel", "Mirror", "Rabbit", "Static", "Codefall", "Bullet-Time"],
                ["Hovercraft", "Signal", "Phone Booth", "Mainframe", "Sentinel", "Spoon", "Backdoor"],
                ["The Construct", "Broadcast Depth", "The Last City", "Green Rain Room"]),
    r"iron ?man|avenger|stark": (["Arc", "Repulsor", "Mark", "Titanium", "Hot-Rod", "Workshop"],
                                 ["Reactor", "Gauntlet", "Thruster", "Heads-Up", "Suit", "Garage"],
                                 ["The Workshop", "Malibu Lab", "Hall of Armor"]),
    r"wall street|wolf of|big short|margin call": (["Bull", "Bear", "Penny", "Blue-Chip", "Short", "Pit"],
                                                    ["Broker", "Ticker", "Call", "Spread", "Bell", "Floor"],
                                                    ["The Pit", "Opening Bell", "Corner Office"]),
    r"ocean'?s|heist|italian job": (["Smooth", "Midnight", "Velvet", "Lucky", "Grand", "Pinstripe"],
                                     ["Vault", "Casino", "Getaway", "Blueprint", "Dealer", "Ace"],
                                     ["The Casino Floor", "Vault Nine", "The Blueprint Room"]),
    r"top ?gun": (["Afterburner", "Danger", "Hard-Deck", "Mach", "Supersonic"],
                  ["Wingman", "Tower", "Carrier", "Flyby", "Ready Room"],
                  ["The Ready Room", "Flight Deck", "Hard Deck"]),
    r"interstellar|gravity|martian|2001|space odyssey": (["Event", "Orbit", "Red-Dust", "Zero-G", "Deep", "Monolith"],
                                                          ["Horizon", "Wormhole", "Lander", "Station", "Probe", "Dock"],
                                                          ["Mission Control", "Docking Ring", "Far Side"]),
    r"blade runner|tron|ghost in": (["Neon", "Replica", "Synth", "Chrome", "Rain", "Grid"],
                                    ["Runner", "Spinner", "Circuit", "Pulse", "Echo", "Arcade"],
                                    ["Neon Rain", "The Grid", "Night Market"]),
    r"back to the future|time machine": (["Flux", "Gigawatt", "Clocktower", "88-MPH", "Hover", "Paradox"],
                                          ["Capacitor", "Almanac", "Timeline", "Lightning", "Garage"],
                                          ["The Clocktower", "Flux Lab", "Timeline Desk"]),
}


def pools(movie):
    m = (movie or "").lower()
    for pat, (a, b, rooms) in THEMES.items():
        if re.search(pat, m):
            return a, b, rooms
    words = [w.capitalize() for w in re.findall(r"[a-zA-Z]{3,}", movie or "") if w.lower() not in ("the", "and", "of", "movie")]
    return words + GENERIC_A, GENERIC_B + words, [f"The {w} Room" for w in words] + ROOMS


def crew(n, movie="", rng=random):
    a, b, _ = pools(movie)
    seen, out = set(), []
    while len(out) < n and len(seen) < 500:
        name = f"{rng.choice(a)} {rng.choice(b)}"
        if name not in seen and name.split()[0] != name.split()[-1]:
            seen.add(name); out.append(name)
        else:
            seen.add(name)
    return out


def room(movie="", rng=random):
    return rng.choice(pools(movie)[2])


if __name__ == "__main__":
    what = sys.argv[1] if len(sys.argv) > 1 else "crew"
    if what == "room":
        print(room(" ".join(sys.argv[2:])))
    else:
        n = int(sys.argv[2]) if len(sys.argv) > 2 else 4
        print("\n".join(crew(n, " ".join(sys.argv[3:]))))
