"""Which sign-ups belong to the same group, although the name is typed differently (Alexander, 2026-12-30).

add_teams(people) gives every entry a "team": the one name its group goes by on /konsept-liste. Nothing is stored:
the entries keep what was typed, and this is worked out each time the list is opened.

  same name    when capitals, spaces, signs, a leading "The" and the year do not count:
               "Fontana", "FONTANA 2027", "Fon tana 27" are one group
  two places   the same name in two regions that REGIONS knows (Bodø and Oslo) is two groups, and the place goes
               into the name: "Fontana (Bodø)", "Fontana (Oslo)". A place it does not know never splits a group
  other name   "Fontana/FT" and "FT (Fontana)" join "Fontana" when the place is the same
  one typo     "Fontanna" joins "Fontana" when both have 7 letters or more and the place is the same

An area that is missing from REGIONS: add the word there, lower case, æ = ae, ø = o, å = a.
"""
import collections
import re
import unicodedata

FOLD = str.maketrans({"æ": "ae", "ø": "o", "å": "a", "ä": "a", "ö": "o", "ü": "u", "ß": "ss"})
YEAR = re.compile(r"(?<!\d)20[2-3]\d(?!\d)|(?<!\d)(?:2[5-9]|3[0-2])\W*$")
NOT_A_NAME = {"dekknavn", "kallenavn", "gruppenavn", "gruppe", "midlertidig"}
NOT_A_PLACE = {"vgs", "vg", "videregaende", "vidaregaande", "vidregaende", "skole", "skule", "gymnas", "gymnasium",
               "avdeling", "og", "i", "pa", "ved"}
TYPO_MIN = 7

# words of an area or school -> region. Only so far apart that one group is unlikely to cover two of them
REGIONS = {word: region for region, words in {
    "oslo": "oslo nordstrand kongshavn lambertseter ullern vika blindern persbraten ohg handels handelsgymnasium katta "
            "hoybraten ostensjo elvebakken nissen nydalen foss valler bjornholt manglerud grefsen ris",
    "asker og baerum": "asker baerum sandvika eikeli stabekk nadderud donski nesbru rud bleker holmen",
    "romerike": "romerike jessheim eidsvoll nannestad skedsmo lillestrom sorumsand bjertnes nittedal lorenskog strommen",
    "follo": "follo nesodden frogn drobak ski oppegard amundsen kolbotn as vestby",
    "ostfold": "fredrikstad sarpsborg moss malakoff jeloy jeloya askim halden mysen",
    "buskerud": "drammen royken modum kongsberg ringerike honefoss hallingdal gol al lier",
    "vestfold": "tonsberg greveskogen horten holmestrand sandefjord larvik faerder",
    "telemark": "skien porsgrunn hjalmar notodden bamble",
    "agder": "kristiansand kkg kvadraturen arendal grimstad mandal setesdal hornnes vennesla",
    "rogaland": "stavanger sandnes svithun svitun bryne haugesund jaren",
    "vestland": "bergen lhg fana nordahl grieg ngv askoy voss kvinnherad kvv os sotra forde",
    "more": "alesund fagerlia molde kristiansund volda ulstein",
    "trondelag": "trondheim byasen strinda tyholt cha kvt stjordal steinkjer levanger namdal rorvik namsos",
    "innlandet": "hamar ottestad ringsaker elverum gjovik lillehammer hadeland valdres tynset kongsvinger",
    "nordland": "bodo lofoten narvik mosjoen rana",
    "troms": "tromso harstad finnsnes alta hammerfest",
}.items() for word in words.split()}


def fold(s):
    s = str(s or "").lower().translate(FOLD)
    return unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode()


def bare(name):
    """The letters and digits of an already folded name, without the year and a leading "the"."""
    full = re.sub(r"[^a-z0-9]", "", name)
    s = YEAR.sub(" ", name).strip()
    s = re.sub(r"[^a-z0-9]", "", re.sub(r"^the\s+(?=\S{3})", "", s))
    return s or full   # a group called just "2027" keeps it


def names(group):
    """(the name, its other names): "Fontana/FT 2027" -> ("fontana", {"ft"})."""
    s = fold(group)
    inside = re.findall(r"[(\[]([^)\]]*)", s)
    parts = [bare(p) for p in re.split(r"[/|]", re.sub(r"[(\[][^)\]]*[)\]]?", " ", s))]
    parts = [p for p in parts if p]
    whole = bare(re.sub(r"[/|()\[\]]", " ", s))
    if not parts or len(parts[0]) < 2:
        return whole, set()
    other = set(parts[1:]) | {bare(p) for p in inside} | ({whole} if len(parts) > 1 else set())
    return parts[0], {o for o in other if len(o) > 1 and not o.isdigit() and o not in NOT_A_NAME} - {parts[0]}


def one_off(a, b):
    """One letter changed, missing or extra, or two neighbours swapped. A digit is never a typo."""
    if a == b or abs(len(a) - len(b)) > 1:
        return False
    i = 0
    while i < min(len(a), len(b)) and a[i] == b[i]:
        i += 1
    x, y = a[i:], b[i:]
    if any(c.isdigit() for c in x[:1] + y[:1]):
        return False
    return x[1:] == y[1:] or x[1:] == y or x == y[1:] or (x[:2] == y[:2][::-1] and x[2:] == y[2:])


class Place:
    def __init__(self, area):
        self.words = {w for w in re.findall(r"[a-z]+", fold(area)) if w not in NOT_A_PLACE}
        self.regions = {REGIONS[w] for w in self.words if w in REGIONS}
        for w in self.words if not self.regions else ():   # "Kongsberh"
            self.regions |= {r for known, r in REGIONS.items() if len(known) > 6 and one_off(w, known)}

    def same(self, other):
        if self.regions and other.regions:
            return bool(self.regions & other.regions)
        return bool({w for w in self.words if len(w) > 1} & other.words)


def split_by_place(people):
    """Entries with one and the same name -> a list of groups: more than one only if two known regions are in it."""
    regions = collections.Counter(r for p in people for r in p["_place"].regions)
    found, placed = [], set()
    for region, _ in regions.most_common():
        mine = [p for p in people if region in p["_place"].regions and id(p) not in placed]
        if mine:
            found.append(mine)
            placed |= {id(p) for p in mine}
    if len(found) < 2:
        return [people]
    for p in people:
        if not p["_place"].regions:   # an unknown place goes with the same words, else with the largest group
            next((g for g in found if any(p["_place"].same(q["_place"]) for q in g)), max(found, key=len)).append(p)
    return found


def best_name(people):
    """The spelling most of them typed; if equal, one with 2027, not all capitals or all small, then the first."""
    n = collections.Counter(p["group"] for p in people)
    return max(sorted(people, key=lambda p: p["created"]), key=lambda p: (
        n[p["group"]], "2027" in p["group"], not p["group"].isupper() and not p["group"].islower()))["group"]


def add_teams(people):
    by_name = collections.defaultdict(list)
    for p in people:
        p["_name"], p["_other"] = names(p["group"])
        p["_place"] = Place(p.get("area"))
        by_name[p["_name"]].append(p)
    groups = [g for same in by_name.values() for g in split_by_place(same)]

    at = collections.defaultdict(list)      # name -> groups
    near = collections.defaultdict(set)     # name with one letter out -> groups: finds typos without comparing all
    for i, g in enumerate(groups):
        name = g[0]["_name"]
        at[name].append(i)
        if len(name) >= TYPO_MIN:
            for k in {name} | {name[:j] + name[j + 1:] for j in range(len(name))}:
                near[k].add(i)

    top = list(range(len(groups)))

    def root(i):
        while top[i] != i:
            i = top[i]
        return i

    def join(i, j):
        if root(i) != root(j) and any(p["_place"].same(q["_place"]) for p in groups[i] for q in groups[j]):
            top[root(j)] = root(i)

    for i, g in enumerate(groups):
        for other in {o for p in g for o in p["_other"]}:
            for j in at.get(other, ()):
                join(i, j)
    for close in near.values():
        close = sorted(close)
        for x, i in enumerate(close):
            for j in close[x + 1:]:
                if one_off(groups[i][0]["_name"], groups[j][0]["_name"]):
                    join(i, j)

    teams = collections.defaultdict(list)
    for i, g in enumerate(groups):
        teams[root(i)] += g
    named = [(best_name(t), t) for t in teams.values()]
    taken = collections.Counter(bare(fold(name)) for name, _ in named)
    for name, team in named:
        if taken[bare(fold(name))] > 1:     # two groups with one name: tell them apart by place
            area = collections.Counter(p.get("area") or "" for p in team).most_common(1)[0][0]
            name = f"{name} ({area or 'uten område'})"
        for p in team:
            p["team"] = name
            del p["_name"], p["_other"], p["_place"]
    return people
