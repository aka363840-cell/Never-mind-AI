"""Word Drop rules - pure Python (no Telegram, no database).

Every two hours the bot posts a stylish picture of one word in each group. The first person to type that word in the
chat wins diamonds. Words are picked from a large common-English pool and a chat never sees the same word again until
the pool has cycled, so every day feels fresh.
"""
from __future__ import annotations

import random
import re

from game.livewords import LONG
from game.wordseek import LIVE_ANSWERS
from game.wordseek_data import ANSWERS

MIN_LEN, MAX_LEN = 5, 9

# Curated 7-9 letter words. 5- and 6-letter words come from the WordSeek answer lists (common everyday English), so
# the whole pool stays readable at a glance - an obscure word in a picture is a bad game.
_SEVEN = """
ability absolute academy account achieve address advance airline airport alcohol alphabet amazing ancient android
another anxiety arrival article athlete attempt attract auction average awesome balance balloon barrier battery
bazaar bearing because bedroom believe benefit bicycle biology blanket blossom brother browser builder cabinet
captain caravan careful carriage cartoon cascade ceiling central century certain chamber channel chapter charity
charter chicken chimney circuit citizen clarity classic climate coconut collect college comfort command comment
company compare compass compete complex concept concert conduct confirm connect consent contact contain content
contest context control convert cooking correct cottage council country courage crystal culture curious current
cycling daytime declare default defense deliver density deposit desktop destiny develop diamond digital diploma
display distant diverse dolphin doorway drawing dreamer edition educate element elevate elegant embrace emotion
emperor endless enhance evening exactly example excited explore express extreme factory fantasy fashion feather
feature festival fiction finance finding fishing fitness flavour flowers fortune forward freedom further gallery
gateway general genuine glacier glimpse gravity harmony harvest healthy history holiday horizon hostile however
hundred husband imagine improve include initial inspire install instant instead journey joyride justice keyboard
kingdom kitchen lantern leading liberty library license machine manager mandate maximum meaning measure medical
meeting mention message million mineral minimum mission mixture monitor monthly morning musical mystery natural
neither network neutral notable nothing obvious offline operate opinion organic outcome outside overall package
painter pancake parallel partner passage patient pattern payment penalty pending perfect perhaps picture pioneer
plastic playful popular portion prairie precise predict premium prepare present prevent primary printer private
problem process produce product profile program project promise promote protect protein provide publish purpose
quality quantum quarter rainbow reality receive recover reflect regular release request require reserve resolve
respect respond restore results retreat reunion revenue reverse science section segment serious service session
shelter silence similar sincere society soldier speaker special sponsor station storage strange student subject
succeed suggest summary sunrise support supreme surface surgeon surprise survive teacher texture thunder tonight
tourism traffic trainer tribute trouble trumpet ukulele uniform upgrade utility vaccine variety various venture
version veteran victory vintage virtual visible vitamin volcano warrior weather welcome welfare western whisper
willing without workout writing
""".split()

_EIGHT = """
absolute abstract academic accident accurate activity addition advocate aircraft alliance ambition analysis
ancestor announce anything apparent applause approach approval argument artistic assemble assembly audience
birthday boundary brilliant building business calendar campaign candidate capacity category ceremony champion
chemical children civilian cleaning clinical clothing coaching comedian commerce complete computer concrete
conflict congress consider constant consumer continue contract contrast convince corridor coverage creation
creative creature criminal critical crossing cultural customer daughter daylight decision decorate decrease
dedicate definite delivery describe designer detailed dialogue diameter disagree disaster discover distance
distinct district division document domestic dominant download dramatic driveway duration economic educated
election electric elephant elevator eligible emphasis employee engineer enormous entrance envelope equality
estimate evaluate eventual everyone evidence exchange exciting exercise existing expanded expected explicit
explorer extended exterior external facility familiar favorite fighting filename finalize firework flagship
flexible floating football footnote forecast fortress fountain fraction frequent friendly frontier function
generate generous gigantic goodness gradient graduate graphics grateful greatest guardian guidance handicap
hardware headline heritage historic homework hospital humanity hydrogen identify identity ideology illusion
imperial incident increase indicate industry informal inherent innocent instance instinct integral interest
interior internal interval investor judgment junction keyboard landmark language laughter learning leverage
lifetime lighting literacy literary location magnetic maintain majority manifest marriage material mechanic
medicine memorial merchant midnight military minority molecule momentum monetary mortgage motivate mountain
movement multiple national negative neighbor notebook numerous obstacle occasion official offshore operator
opposite optimism optional ordinary organize original outbreak overhead parallel particle passport patience
peaceful personal persuade physical pipeline platform pleasant pleasure portrait position positive possible
powerful practice precious predator presence preserve pressure previous princess priority prisoner probably
producer profound progress prohibit proposal prospect protocol provider province purchase quantity question
rational reaction recovery regional register regulate relation relative relevant reliable remember reminder
reporter research resident resource response restrict romantic sandwich scenario schedule security sentence
separate sequence sergeant shipment shoulder simplify skeleton software solution somewhat southern spectrum
spending standard standing strategy strength struggle stunning suddenly sunlight sunshine superior supplier
surround survival swimming symbolic sympathy syndrome talented teaching teenager template tendency terminal
terrible thinking thousand together tomorrow tracking training transfer treasure triangle trillion tropical
ultimate umbrella universe unlikely valuable variable vertical violence volunteer warranty weakness wherever
wildlife wireless workshop
""".split()

_NINE = """
adventure afternoon agreement algorithm alignment apartment apparatus architect assurance attendance attention
beautiful beginning breakfast broadcast butterfly celebrate challenge chocolate christmas cigarette classical
coastline community companion complaint component condition confident confusion connected continent continued
corporate curiosity dangerous different difficult dimension direction disappear discovery diversity education
effective emergency emotional encourage entertain equipment essential establish evolution excellent exception
executive existence expansion expensive expertise explosion expression extinction fantastic favourite financial
fireplace footprint formation framework frequency furniture gentleman gorgeous gratitude guarantee happiness
harmonica highlight historian household hurricane important impressive inclusion incredible influence innovation
inspector intention interview invisible knowledge landscape legendary librarian lifestyle lightning limitation
literature magazine meanwhile mechanism messenger milestone moonlight necessary newsletter nightmare nutrition
objective obsession orchestra overnight paragraph passenger passionate perfection permanent personnel pineapple
portfolio practical precision pregnancy president principle privilege procedure professor programme promising
prototype publisher radiation recognize recommend reference reflection regarding regardless relations represent
reputation satellite scientist sculpture secretary sensitive signature situation something spacecraft spectacle
spiritual spotlight structure substance suffering surrender suspense temporary testimony therefore thickness
threshold tradition translate transport treatment uncertain wonderful workplace
""".split()


def _build_pool() -> tuple[str, ...]:
    words = set()
    for length in (5, 6):
        words.update(w.lower() for w in ANSWERS[length])
    words.update(_SEVEN + _EIGHT + _NINE)
    return tuple(sorted(w for w in words if MIN_LEN <= len(w) <= MAX_LEN and w.isalpha()))


WORDS: tuple[str, ...] = _build_pool()
WORD_SET: frozenset[str] = frozenset(WORDS)
_CLEAN = re.compile(r"[^a-z]")


def normalize(text: str) -> str:
    """Lower-case letters only: 'Butterfly!' / 'b u t t e r f l y' both match the word butterfly."""
    return _CLEAN.sub("", (text or "").lower())


def matches(secret: str, text: str) -> bool:
    return bool(secret) and normalize(text) == secret.lower()


def pick_word(avoid: set[str] | None = None, rng: random.Random | None = None) -> str:
    """A random pool word, never one in `avoid` (falls back to the whole pool if every word is avoided)."""
    live = tuple(w for n in range(MIN_LEN, MAX_LEN + 1) for w in (LONG.get(n) or LIVE_ANSWERS.get(n, ())))      # fresh everyday words from the web
    base = live if len(live) >= 200 else WORDS                                                                   # (empty -> the built-in list)
    pool = base if not avoid else [w for w in base if w not in avoid] or list(base)
    return (rng or random).choice(pool)


def letters(word: str) -> str:
    return f"{len(word)} letters"


def next_delay_s(interval_h: float, rng: random.Random | None = None) -> float:
    """A small +/- 4% jitter so dozens of groups do not all drop at the same second."""
    base = max(1.0, interval_h * 3600)
    return base * (rng or random).uniform(0.96, 1.04)
