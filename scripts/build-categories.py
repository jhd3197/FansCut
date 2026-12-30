"""Rebuild fanscut/categories/lists.json, the categories FansCut can fill from a library.

    python scripts/build-categories.py

Each category below says where its films come from: Wikidata's genres, subjects, awards and
studios (public domain, CC0), whole film series, and films added by name where Wikidata's
tags miss the obvious ones. The result is only TMDB ids, best known first. Every film added
by name must be found, so a typo stops the build.
"""

from __future__ import annotations

import collections
import json
import runpy
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
PACKAGE = HERE.parent / "fanscut"
OUT = PACKAGE / "categories" / "lists.json"
ask = runpy.run_path(str(HERE / "build-film-series.py"))["ask"]
KNOWN = 6  # Wikipedias a film is in: fewer, and it is hardly in anyone's library
MOST = 700  # films in a category, the best known ones
GENRE, SUBJECT, AWARD, STUDIO = "wdt:P136|wdt:P31", "wdt:P921", "wdt:P166", "wdt:P272"

# id: (name, the intermission that suits it, what it is made of)
CATEGORIES: dict[str, tuple[str, str, dict[str, Any]]] = {
    "magic": ("Magic", "spellbound", {
        SUBJECT: "Q81741 Q1616828 Q259745",  # magic, witch, witchcraft
        "series": ["Harry Potter", "Fantastic Beasts"],
        "films": ["Practical Magic (1998)", "The Craft (1996)", "Hocus Pocus (1993)",
                  "Hocus Pocus 2 (2022)", "Doctor Strange (2016)",
                  "Doctor Strange in the Multiverse of Madness (2022)", "The Witches (1990)",
                  "The Witches (2020)", "Nanny McPhee (2005)", "Mary Poppins (1964)",
                  "Mary Poppins Returns (2018)", "Bedknobs and Broomsticks (1971)",
                  "The Sorcerer's Apprentice (2010)", "The Sword in the Stone (1963)",
                  "Kiki's Delivery Service (1989)", "Howl's Moving Castle (2004)",
                  "Stardust (2007)", "Matilda (1996)", "Encanto (2021)", "Onward (2020)",
                  "The Prestige (2006)", "The Illusionist (2006)", "Now You See Me (2013)",
                  "Now You See Me 2 (2016)", "Maleficent (2014)", "Wicked (2024)",
                  "The Wizard of Oz (1939)", "Oz the Great and Powerful (2013)",
                  "Fantasia (1940)", "Fantasia 2000 (1999)", "Aladdin (1992)", "Aladdin (2019)"],
    }),
    "epic-fantasy": ("Epic fantasy", "dragonfire", {
        GENRE: "Q129558045 Q130130466",  # fantasy epic, sword and sorcery
        "series": ["The Lord of the Rings", "The Hobbit trilogy", "How to Train Your Dragon",
                   "The Chronicles of Narnia"],
        "films": ["Dragonheart (1996)", "Eragon (2006)", "Willow (1988)",
                  "The Princess Bride (1987)", "Ladyhawke (1985)", "Legend (1985)",
                  "The Dark Crystal (1982)", "The NeverEnding Story (1984)",
                  "Dungeons & Dragons: Honor Among Thieves (2023)", "Warcraft (2016)",
                  "Reign of Fire (2002)", "Raya and the Last Dragon (2021)",
                  "The Golden Compass (2007)", "Damsel (2024)"],
    }),
    "fairy-tales": ("Fairy tales", "firefly", {
        GENRE: "Q1957385",
        "films": ["Cinderella (1950)", "Snow White and the Seven Dwarfs (1937)",
                  "Sleeping Beauty (1959)", "Beauty and the Beast (1991)",
                  "Beauty and the Beast (2017)", "The Little Mermaid (1989)", "Tangled (2010)",
                  "Frozen (2013)", "Frozen 2 (2019)", "Shrek (2001)", "Shrek 2 (2004)",
                  "Puss in Boots (2011)", "Puss in Boots: The Last Wish (2022)",
                  "Enchanted (2007)", "Ella Enchanted (2004)", "Pan's Labyrinth (2006)"],
    }),
    "superheroes": ("Superheroes", "halftone", {GENRE: "Q1535153", SUBJECT: "Q188784"}),
    "space": ("Space", "jumpgate", {
        GENRE: "Q66914288 Q135246202",  # space adventure, space western
        SUBJECT: "Q180046 Q834826",  # space exploration, interstellar travel
        "series": ["Star Wars", "Star Trek", "Guardians of the Galaxy"],
        "films": ["Gravity (2013)", "Interstellar (2014)", "Apollo 13 (1995)",
                  "The Martian (2015)", "2001: A Space Odyssey (1968)", "First Man (2018)",
                  "Ad Astra (2019)", "Sunshine (2007)", "Moon (2009)", "Alien (1979)",
                  "Aliens (1986)", "Serenity (2005)", "WALL-E (2008)", "Contact (1997)",
                  "Passengers (2016)", "The Fifth Element (1997)", "Galaxy Quest (1999)",
                  "Dune (2021)", "Dune: Part Two (2024)", "The Right Stuff (1983)",
                  "Lightyear (2022)", "Spaceballs (1987)", "Event Horizon (1997)",
                  "Armageddon (1998)"],
    }),
    "time-travel": ("Time travel", "leader", {
        GENRE: "Q104765957", SUBJECT: "Q182154 Q186610"}),  # time travel, time loop
    "robots": ("Robots and AI", "helix", {
        SUBJECT: "Q11012 Q11660",  # robot, artificial intelligence
        "series": ["Terminator", "Transformers", "RoboCop"],
        "films": ["Short Circuit (1986)", "Blade Runner (1982)", "Blade Runner 2049 (2017)",
                  "Ex Machina (2014)",
                  "I, Robot (2004)", "A.I. Artificial Intelligence (2001)", "WALL-E (2008)",
                  "The Iron Giant (1999)", "Big Hero 6 (2014)", "Robots (2005)", "Her (2013)",
                  "Chappie (2015)", "Real Steel (2011)", "Bicentennial Man (1999)",
                  "Metropolis (1927)", "Westworld (1973)", "M3GAN (2022)", "The Matrix (1999)",
                  "Next Gen (2018)", "The Wild Robot (2024)", "The Creator (2023)",
                  "Upgrade (2018)", "Pacific Rim (2013)"],
    }),
    "cyberpunk": ("Cyberpunk", "neon", {GENRE: "Q174526 Q116778237"}),
    "aliens": ("Aliens", "orbit", {
        SUBJECT: "Q2447078 Q181508",
        "series": ["Alien", "Predator", "Men in Black"],
        "films": ["E.T. the Extra-Terrestrial (1982)", "District 9 (2009)", "Arrival (2016)",
                  "Close Encounters of the Third Kind (1977)", "Signs (2002)",
                  "Edge of Tomorrow (2014)", "The Thing (1982)", "Lilo & Stitch (2002)",
                  "Nope (2022)"],
    }),
    "monsters": ("Dinosaurs and giant monsters", "sunvault", {
        GENRE: "Q1065444", SUBJECT: "Q430",  # kaiju; dinosaur
        "series": ["Jurassic Park"],
        "films": ["Godzilla (2014)", "Godzilla vs. Kong (2021)", "Cloverfield (2008)",
                  "Pacific Rim (2013)", "King Kong (2005)",
                  "Kong: Skull Island (2017)", "The Good Dinosaur (2015)", "Rampage (2018)"],
    }),
    "vampires": ("Vampires and werewolves", "vespers", {
        GENRE: "Q2137852 Q5258881", SUBJECT: "Q46721"}),
    "zombies": ("Zombies", "threshold", {GENRE: "Q3072049 Q1747837", SUBJECT: "Q9406"}),
    "ghosts": ("Ghosts and haunted houses", "threshold", {
        GENRE: "Q31888058", SUBJECT: "Q545599 Q45529",
        "series": ["Ghostbusters"]}),
    "slashers": ("Slashers", "cutaway", {GENRE: "Q853630"}),
    "sharks": ("Sharks and wild beasts", "tide", {
        GENRE: "Q1696148 Q109626272", SUBJECT: "Q7372"}),
    "halloween": ("Halloween night", "vespers", {
        GENRE: "Q116918819", SUBJECT: "Q251868",
        "films": ["Hocus Pocus (1993)", "Hocus Pocus 2 (2022)", "Beetlejuice (1988)",
                  "The Nightmare Before Christmas (1993)", "Halloween (1978)", "Coraline (2009)",
                  "Monster House (2006)", "Casper (1995)", "The Addams Family (1991)",
                  "Addams Family Values (1993)", "Corpse Bride (2005)", "Trick 'r Treat (2007)",
                  "Hotel Transylvania (2012)", "Ghostbusters (1984)", "Goosebumps (2015)",
                  "Frankenweenie (2012)", "Edward Scissorhands (1990)"],
    }),
    "christmas": ("Christmas", "bluehour", {
        GENRE: "Q28026639", SUBJECT: "Q19809 Q315796",
        "films": ["Die Hard (1988)", "Home Alone (1990)", "Gremlins (1984)", "Elf (2003)",
                  "The Polar Express (2004)", "Klaus (2019)", "The Holiday (2006)",
                  "The Nightmare Before Christmas (1993)", "Love Actually (2003)"],
    }),
    "heists": ("Heists", "brass", {
        GENRE: "Q496523", SUBJECT: "Q806824",
        "films": ["Inception (2010)", "Heat (1995)", "Now You See Me (2013)",
                  "The Italian Job (2003)", "Inside Man (2006)", "Ant-Man (2015)",
                  "Baby Driver (2017)", "The Town (2010)", "Reservoir Dogs (1992)"],
    }),
    "spies": ("Spies", "silhouette", {
        GENRE: "Q2297927 Q133857225", SUBJECT: "Q165950",
        "series": ["James Bond", "Mission: Impossible", "Bourne", "Austin Powers"],
        "films": ["Kingsman: The Secret Service (2014)", "Spy Kids (2001)", "Spy (2015)",
                  "The Man from U.N.C.L.E. (2015)", "Atomic Blonde (2017)", "Argylle (2024)"],
    }),
    "gangsters": ("Gangsters", "velvet", {
        GENRE: "Q33130924 Q7444356 Q731194", "series": ["The Godfather"],
        "films": ["Goodfellas (1990)", "Casino (1995)", "Scarface (1983)", "The Departed (2006)",
                  "The Untouchables (1987)", "Donnie Brasco (1997)", "The Irishman (2019)",
                  "Road to Perdition (2002)", "Snatch (2000)", "City of God (2002)"],
    }),
    "whodunits": ("Whodunits and detectives", "dossier", {
        GENRE: "Q116680132 Q25533274",
        "films": ["Knives Out (2019)", "Glass Onion: A Knives Out Mystery (2022)", "Clue (1985)",
                  "Murder on the Orient Express (1974)", "Murder on the Orient Express (2017)",
                  "Death on the Nile (2022)", "A Haunting in Venice (2023)",
                  "Sherlock Holmes (2009)", "Sherlock Holmes: A Game of Shadows (2011)",
                  "Gosford Park (2001)", "Seven (1995)", "Zodiac (2007)",
                  "The Girl with the Dragon Tattoo (2011)", "Shutter Island (2010)",
                  "See How They Run (2022)", "Enola Holmes (2020)", "Memento (2000)"],
    }),
    "noir": ("Noir", "silhouette", {GENRE: "Q185867 Q2421031"}),
    "courtroom": ("Courtroom", "dossier", {
        GENRE: "Q643873 Q3072039",
        "films": ["12 Angry Men (1957)", "A Few Good Men (1992)", "To Kill a Mockingbird (1962)",
                  "My Cousin Vinny (1992)", "Primal Fear (1996)", "The Lincoln Lawyer (2011)",
                  "The Trial of the Chicago 7 (2020)", "Anatomy of a Murder (1959)",
                  "Philadelphia (1993)", "A Time to Kill (1996)"],
    }),
    "prison": ("Behind bars", "cutaway", {
        GENRE: "Q586250", SUBJECT: "Q598041",
        "films": ["The Shawshank Redemption (1994)", "The Green Mile (1999)",
                  "Escape from Alcatraz (1979)", "Cool Hand Luke (1967)", "Con Air (1997)",
                  "The Great Escape (1963)", "Escape Plan (2013)", "Papillon (1973)"],
    }),
    "pirates": ("Pirates and treasure", "blacksail", {
        GENRE: "Q2096633 Q22981906 Q222639", SUBJECT: "Q45393 Q12281707",
        "series": ["Pirates of the Caribbean", "Indiana Jones", "National Treasure"],
        "films": ["The Goonies (1985)", "Treasure Planet (2002)", "Uncharted (2022)",
                  "The Mummy (1999)", "Romancing the Stone (1984)", "Hook (1991)",
                  "The Lost City (2022)", "The Adventures of Tintin (2011)",
                  "Jungle Cruise (2021)", "Tomb Raider (2018)"],
    }),
    "westerns": ("Westerns", "saddle", {GENRE: "Q172980 Q212781 Q491158 Q78528852"}),
    "samurai": ("Samurai and ninjas", "ronin", {
        GENRE: "Q169672 Q3745429", SUBJECT: "Q38142",
        "films": ["Kill Bill: Volume 1 (2003)", "Kill Bill: Volume 2 (2004)",
                  "The Last Samurai (2003)", "Seven Samurai (1954)", "47 Ronin (2013)"],
    }),
    "martial-arts": ("Martial arts", "secondwind", {
        GENRE: "Q1033891 Q3072042 Q15858553", "series": ["The Karate Kid"]}),
    "knights": ("Knights and castles", "dragonfire", {
        GENRE: "Q10654943 Q3327002", SUBJECT: "Q45792"}),
    "ancient-worlds": ("Ancient worlds", "atrium", {
        GENRE: "Q1433443", SUBJECT: "Q34726",
        "films": ["Gladiator (2000)", "Gladiator II (2024)", "Troy (2004)", "300 (2006)",
                  "Ben-Hur (1959)", "Spartacus (1960)", "Hercules (1997)", "Alexander (2004)",
                  "Apocalypto (2006)"],
    }),
    "sports": ("Sports", "marquee", {
        GENRE: "Q1339864 Q895583 Q3076696 Q111278985 Q113930130 Q108212954",
        SUBJECT: "Q32112 Q5369 Q5372 Q41323", "series": ["Rocky"],
        "films": ["Creed (2015)", "Creed II (2018)", "Creed III (2023)"]}),
    "fast-cars": ("Fast cars", "nightrun", {
        SUBJECT: "Q5386", "series": ["Fast & Furious", "Cars", "The Transporter"],
        "films": ["Rush (2013)", "Ford v Ferrari (2019)", "Baby Driver (2017)", "Drive (2011)",
                  "Days of Thunder (1990)", "Le Mans (1971)", "Gone in 60 Seconds (2000)",
                  "Bullitt (1968)", "Speed Racer (2008)", "Need for Speed (2014)",
                  "Gran Turismo (2023)", "F1 (2025)", "Mad Max: Fury Road (2015)",
                  "The Italian Job (2003)", "Death Proof (2007)", "Vanishing Point (1971)",
                  "Smokey and the Bandit (1977)", "Senna (2010)"],
    }),
    "world-war-2": ("World War II", "leader", {
        SUBJECT: "Q362",
        "films": ["Saving Private Ryan (1998)", "Dunkirk (2017)", "Inglourious Basterds (2009)",
                  "Schindler's List (1993)", "The Pianist (2002)", "Hacksaw Ridge (2016)",
                  "Fury (2014)", "Das Boot (1981)", "The Imitation Game (2014)",
                  "Oppenheimer (2023)", "Jojo Rabbit (2019)", "Life Is Beautiful (1997)",
                  "Pearl Harbor (2001)", "Greyhound (2020)", "Darkest Hour (2017)"],
    }),
    "war": ("War", "leader", {GENRE: "Q369747 Q4774498 Q116456802"}),
    "disasters": ("Disasters", "landfall", {GENRE: "Q846544"}),
    "end-of-the-world": ("The end of the world", "northlight", {
        GENRE: "Q1341051 Q47009776", "series": ["Mad Max"]}),
    "dystopia": ("Dystopias", "splitflap", {
        GENRE: "Q20443008", "series": ["The Hunger Games", "The Divergent Series", "Maze Runner"]}),
    "survival": ("Survival", "northlight", {
        GENRE: "Q15898171", SUBJECT: "Q104482419",
        "films": ["Cast Away (2000)", "127 Hours (2010)", "The Revenant (2015)",
                  "The Martian (2015)", "Life of Pi (2012)", "Society of the Snow (2023)",
                  "The Grey (2012)", "Everest (2015)", "All Is Lost (2013)", "Alive (1993)"],
    }),
    "musicals": ("Musicals", "velvet", {GENRE: "Q842256 Q643684 Q1548170"}),
    "dance": ("Dance", "vinyl", {
        GENRE: "Q3072043", "films": ["Step Up (2006)", "Dirty Dancing (1987)", "Footloose (1984)",
                                     "Flashdance (1983)", "Billy Elliot (2000)"]}),
    "road-trips": ("Road trips", "fastback", {GENRE: "Q628165"}),
    "high-school": ("High school", "popcorn", {GENRE: "Q18450913 Q1146335"}),
    "coming-of-age": ("Growing up", "daybreak", {GENRE: "Q102429885"}),
    "rom-coms": ("Romantic comedies", "afterglow", {GENRE: "Q118612349"}),
    "buddy-cops": ("Buddy cops", "neon", {
        GENRE: "Q4984974", "series": ["Rush Hour", "Lethal Weapon", "Bad Boys"]}),
    "spoofs": ("Spoofs and mockumentaries", "popcorn", {GENRE: "Q622548 Q459435"}),
    "found-footage": ("Found footage", "aperture", {GENRE: "Q3272147 Q109628205"}),
    "true-stories": ("True stories", "house", {GENRE: "Q645928 Q104559206"}),
    "anime": ("Anime", "skyrail", {GENRE: "Q20650540"}),
    "stop-motion": ("Stop motion", "fold", {
        GENRE: "Q18089587",
        "films": ["Coraline (2009)", "ParaNorman (2012)", "The Boxtrolls (2014)",
                  "Kubo and the Two Strings (2016)", "Missing Link (2019)", "Chicken Run (2000)",
                  "Wallace & Gromit: The Curse of the Were-Rabbit (2005)", "Early Man (2018)",
                  "The Nightmare Before Christmas (1993)", "Corpse Bride (2005)",
                  "Frankenweenie (2012)", "Fantastic Mr. Fox (2009)", "Isle of Dogs (2018)",
                  "Shaun the Sheep Movie (2015)", "Mary and Max (2009)",
                  "James and the Giant Peach (1996)", "Guillermo del Toro's Pinocchio (2022)"],
    }),
    "pixar": ("Pixar", "daybreak", {STUDIO: "Q127552"}),
    "ghibli": ("Studio Ghibli", "skyrail", {STUDIO: "Q182950"}),
    "disney-animation": ("Disney Animation", "firefly", {STUDIO: "Q1047410"}),
    "marvel-studios": ("Marvel Studios", "ascendant", {STUDIO: "Q367466"}),
    "best-picture": ("Best Picture winners", "marquee", {AWARD: "Q102427"}),
    "best-animated": ("Best Animated Feature winners", "marquee", {AWARD: "Q106800"}),
}

TAGGED = """SELECT DISTINCT ?tag ?film ?tmdb ?links WHERE {
  VALUES ?tag { %s }
  ?film %s ?tag ; wdt:P4947 ?tmdb ; wikibase:sitelinks ?links . FILTER(?links >= %d) }"""
NAMED = """SELECT DISTINCT ?name ?film ?tmdb ?links ?date WHERE {
  VALUES ?name { %s }
  ?film rdfs:label ?name ; wdt:P4947 ?tmdb ; wikibase:sitelinks ?links ; wdt:P577 ?date . }"""
SMALL = """SELECT DISTINCT ?film WHERE {
  { ?film wdt:P31 wd:Q24862 . } UNION { ?film wdt:P31|wdt:P136 wd:Q185529 . }
  UNION { ?film wdt:P31 wd:Q506240 . }  # shorts, adult films, television films
  ?film wdt:P4947 [] ; wikibase:sitelinks ?links . FILTER(?links >= %d) }"""
FAME = """SELECT ?tmdb ?links WHERE {
  VALUES ?tmdb { %s } ?film wdt:P4947 ?tmdb ; wikibase:sitelinks ?links . }"""
LANGUAGES = ("en", "mul")


def tagged(prop: str) -> dict[str, list[dict[str, str]]]:
    tags = sorted({t for _, _, about in CATEGORIES.values() for t in about.get(prop, "").split()})
    out = collections.defaultdict(list)
    for i in range(0, len(tags), 25):
        some = " ".join(f"wd:{t}" for t in tags[i:i + 25])
        for r in ask(TAGGED % (some, prop, KNOWN)):
            out[r["tag"]].append(r)
    empty = [t for t in tags if not out[t]]
    if empty:
        raise SystemExit(f"nothing tagged {prop} {', '.join(empty)}")
    return out


def named() -> dict[str, dict[str, str]]:
    """"Title (year)" -> the film. Its first release may be a year earlier (a festival)."""
    wanted = sorted({f for _, _, about in CATEGORIES.values() for f in about.get("films", [])})
    rows = collections.defaultdict(list)
    for i in range(0, len(wanted), 120):
        names = " ".join(json.dumps(f[:-7], ensure_ascii=False) + f"@{lang}"
                         for f in wanted[i:i + 120] for lang in LANGUAGES)
        for r in ask(NAMED % names):
            rows[r["name"]].append(r)
    out, missing = {}, []
    for f in wanted:
        year = int(f[-5:-1])
        near = [r for r in rows[f[:-7]] if r["date"][:4].isdigit()  # some are "unknown"
                and abs(int(r["date"][:4]) - year) <= 1]
        if near:
            out[f] = max(near, key=lambda r: int(r["links"]))
        else:
            missing.append(f)
    if missing:
        raise SystemExit(f"no such film: {', '.join(missing)}")
    return out


def build() -> list[dict[str, Any]]:
    tags = {p: tagged(p) for p in (GENRE, SUBJECT, AWARD, STUDIO)}
    films, small = named(), {r["film"] for r in ask(SMALL % KNOWN)}
    series = {name: [f[0] for f in entries] for _, name, entries in json.loads(
        (PACKAGE / "virtual" / "series.json").read_text(encoding="utf-8"))}
    wanted = {s for _, _, about in CATEGORIES.values() for s in about.get("series", [])}
    if wanted - set(series):
        raise SystemExit(f"not in series.json: {', '.join(sorted(wanted - set(series)))}")
    links = {int(r["tmdb"]): int(r["links"]) for p in tags for rows in tags[p].values()
             for r in rows if r["tmdb"].isdigit()}
    links |= {int(r["tmdb"]): int(r["links"]) for r in films.values()}
    links |= {int(r["tmdb"]): int(r["links"]) for r in ask(FAME % " ".join(
        f'"{t}"' for t in sorted({t for s in wanted for t in series[s]} - set(links))))}
    out = []
    for cid, (name, style, about) in CATEGORIES.items():
        by_name = {int(films[f]["tmdb"]) for f in about.get("films", [])}
        for s in about.get("series", []):
            by_name |= set(series[s])
        found = {int(r["tmdb"]) for p in tags for t in about.get(p, "").split()
                 for r in tags[p][t] if r["film"] not in small and r["tmdb"].isdigit()}
        best = sorted(found - by_name, key=lambda t: (-links[t], t))[:max(0, MOST - len(by_name))]
        ids = sorted({*by_name, *best}, key=lambda t: (-links.get(t, 0), t))
        out.append({"id": cid, "name": name, "style": style, "films": ids})
        print(f"{name}: {len(ids)}")
    return out


if __name__ == "__main__":
    lists = build()
    OUT.write_text("[\n" + ",\n".join(json.dumps(c, ensure_ascii=False, separators=(",", ":"))
                                      for c in lists) + "\n]\n", encoding="utf-8", newline="\n")
    print(f"{len(lists)} categories, {len({f for c in lists for f in c['films']})} films")
