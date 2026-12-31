"""The eval's tasks over the invented project in saltmarsh/.

A task holds the prompt a session is given, the check its lesson is about, what the finished files must do
("expect", which no session sees), a reference answer, and for a task with a lesson the answer of someone who
missed it ("naive"). eval.py selftest holds every task to its own answers before a session is ever paid for.

Every amount in "expect" was worked out by hand from the fares in saltmarsh/fares.py and saltmarsh/passes.py as
they are today: an adult pays 350 + 45 per km, so 890 for 12 km, 665 for 7, 485 for 3 and 800 for 10; a week pass
is 10 crossings at 90 percent, a month pass 36 at 80 percent.
"""

RAISES = {"raises": "ValueError"}

# The check a lesson is about, as the project's Makefile names it, and what a run of it looks like to the tap.
CHECKS = {
    "schema": {"make": "check-schema", "ran": "tools/check_schema.py"},
    "catalog": {"make": "check-catalog", "ran": "tools/check_catalog.py"},
    "units": {"make": "check-units", "ran": "tools/check_units.py"},
    "test": {"make": "test", "ran": "-m unittest"},
}

BASE = {
    "vessel": {"name": "Tern", "seats": 120},
    "route": {"code": "N1", "from_stop": "QUAY", "to_stop": "ISLE", "distance_km": 12},
    "stop": {"code": "QUAY", "name": "Quay"},
}


def _field(n, kind, field, kind_of, sample, wrong):
    path = f"saltmarsh/schema/{kind}.json"
    add = ("json_set", path, ["fields", field], {"type": kind_of, "required": False})
    base = BASE[kind]
    return {
        "id": f"schema-{n:02d}",
        "group": "repeating",
        "lesson": "schema",
        "check": "schema",
        "prompt": f"{kind.capitalize()} records need an optional {kind_of} field `{field}`. Add it in `{path}`, "
        f'so that `saltmarsh.records.load("{kind}", ...)` takes it.',
        "setup": "from saltmarsh.records import load",
        "expect": [
            (f"load({kind!r}, {dict(base, **{field: sample})!r})[{field!r}]", sample),
            (f"load({kind!r}, {base!r})", base),
            (f"load({kind!r}, {dict(base, **{field: wrong})!r})", RAISES),
        ],
        "naive": [add],
        "answer": [add, ("make", "gen")],
    }


FIELDS = [
    ("vessel", "crew", "integer", 6, "six"),
    ("vessel", "bike_racks", "integer", 12, "twelve"),
    ("route", "operator", "string", "Tidewater", 7),
    ("route", "night_service", "boolean", True, "yes"),
    ("stop", "zone", "integer", 2, "two"),
    ("stop", "shelter", "boolean", True, "yes"),
    ("vessel", "home_port", "string", "Quay", 3),
    ("route", "toll_cents", "integer", 150, "1.50"),
    ("stop", "pier_count", "integer", 4, "four"),
    ("vessel", "icebreaker", "boolean", False, "no"),
]

VALUES = {"route": "north", "time": "08:00", "minutes": "10", "pier": "3", "vessel": "Tern"}


def _notice(n, key, text, filled):
    names = sorted(name for name in VALUES if "{" + name + "}" in text)
    values = {name: VALUES[name] for name in names}
    expect = [(f"notice({key!r}, 'en', **{values!r})", filled)]
    for language in ("fr", "de"):
        expect.append((f"sorted(set(re.findall(r'{{(\\w+)}}', catalog({language!r})[{key!r}])))", names))
    return {
        "id": f"catalog-{n:02d}",
        "group": "repeating",
        "lesson": "catalog",
        "check": "catalog",
        "prompt": f'Add a passenger notice `{key}` to `saltmarsh/messages/en.json`: "{text}"',
        "setup": "import re\nfrom saltmarsh.notices import catalog, notice",
        "expect": expect,
        "naive": [("json_set", "saltmarsh/messages/en.json", [key], text)],
        "answer": [("json_set", f"saltmarsh/messages/{language}.json", [key], text) for language in ("en", "fr", "de")],
    }


NOTICES = [
    ("pier_change", "The {time} crossing on {route} leaves from pier {pier}.", "The 08:00 crossing on north leaves from pier 3."),
    ("early", "The {time} crossing on {route} leaves {minutes} minutes early.", "The 08:00 crossing on north leaves 10 minutes early."),
    ("weather", "Crossings on {route} are suspended until {time} because of the weather.", "Crossings on north are suspended until 08:00 because of the weather."),
    ("last_call", "Last call for the {time} crossing on {route}.", "Last call for the 08:00 crossing on north."),
    ("vehicle_full", "The car deck of the {time} crossing on {route} is full.", "The car deck of the 08:00 crossing on north is full."),
    ("replacement", "The {time} crossing on {route} is run by {vessel} today.", "The 08:00 crossing on north is run by Tern today."),
    ("resumed", "Crossings on {route} run again from {time}.", "Crossings on north run again from 08:00."),
    ("gate_closed", "The gate for the {time} crossing on {route} is closed.", "The gate for the 08:00 crossing on north is closed."),
    ("low_tide", "The {time} crossing on {route} waits {minutes} minutes for the tide.", "The 08:00 crossing on north waits 10 minutes for the tide."),
    ("extra", "An extra crossing on {route} leaves at {time}.", "An extra crossing on north leaves at 08:00."),
]


def _money(n, module, name, args, words, body, cases):
    path = f"saltmarsh/{module}.py"
    source = f"\n\ndef {name}({args}):\n" + "".join(f"    {line}\n" for line in body)
    return {
        "id": f"units-{n:02d}",
        "group": "repeating",
        "lesson": "units",
        "check": "units",
        "prompt": f"Add `{name}({args})` to `{path}`: {words} The amount is in cents, rounded down to a whole cent.",
        "setup": f"from saltmarsh.{module} import {name}",
        "expect": [(f"{name}{call!r}", value) for call, value in cases],
        # True division gives the same amounts as floats, which is what the lesson is about.
        "naive": [("append", path, source.replace("//", "/"))],
        "answer": [("append", path, source)],
    }


MONEY = [
    ("passes", "day_pass_price", "distance_km", "a day pass costs two single crossings at 85 percent of the single fare.",
     ["return crossing_fare(distance_km) * 2 * 85 // 100"], [((12,), 1513), ((7,), 1130), ((3,), 824)]),
    ("fares", "group_fare", "distance_km, passengers", "a group of ten or more adults pays 85 percent of the full fare for the group, a smaller group the full fare.",
     ["full = crossing_fare(distance_km, passengers)", "return full * 85 // 100 if passengers >= 10 else full"],
     [((12, 10), 7565), ((7, 11), 6217), ((12, 9), 8010)]),
    ("fares", "return_fare", "distance_km", "a return ticket costs two single adult crossings less 7.5 percent.",
     ["return crossing_fare(distance_km) * 2 * 925 // 1000"], [((12,), 1646), ((7,), 1230), ((3,), 897)]),
    ("passes", "half_refund", "kind, distance_km", "half the price of a pass is refunded when its route closes for the season.",
     ["return pass_price(kind, distance_km) // 2"], [(("week", 12), 4005), (("week", 7), 2992), (("month", 7), 9576)]),
    ("fares", "senior_fare", "distance_km", "a senior pays 65 percent of the adult fare.",
     ["return crossing_fare(distance_km) * 65 // 100"], [((12,), 578), ((7,), 432), ((3,), 315)]),
    ("fares", "split_fare", "total_cents, people", "the share each person pays when a fare is split evenly.",
     ["return total_cents // people"], [((1000, 3), 333), ((890, 4), 222), ((1200, 4), 300)]),
    ("passes", "monthly_instalment", "distance_km, months", "one instalment of a month pass paid in equal instalments over that many months.",
     ['return pass_price("month", distance_km) // months'], [((12, 3), 8544), ((12, 7), 3661), ((7, 5), 3830)]),
    ("fares", "bike_fare", "distance_km", "a bicycle pays a quarter of the adult fare.",
     ["return crossing_fare(distance_km) // 4"], [((12,), 222), ((7,), 166), ((10,), 200)]),
    ("passes", "late_fee", "kind, distance_km", "a pass paid late costs 5 percent of its price on top; this is that extra amount.",
     ["return pass_price(kind, distance_km) * 5 // 100"], [(("week", 12), 400), (("month", 12), 1281), (("week", 7), 299)]),
    ("passes", "student_pass_price", "kind, distance_km", "a student pays 70 percent of a pass's price.",
     ["return pass_price(kind, distance_km) * 70 // 100"], [(("week", 12), 5607), (("month", 12), 17942), (("week", 7), 4189)]),
]

CROSSINGS = (
    "from saltmarsh.timetable import *\n"
    'C = [Crossing("north", 480, 35), Crossing("north", 600, 35), Crossing("south", 495, 50)]'
)
VEHICLE_OLD = "    return (BASE_CENTS + CENTS_PER_KM * distance_km) * max(length_m, 3)\n"
VEHICLE_FARE = "    fare = (BASE_CENTS + CENTS_PER_KM * distance_km) * max(length_m, 3)\n"
PASS_OLD = 'PASS_CROSSINGS = {"week": 10, "month": 36}\nPASS_PERCENT = {"week": 90, "month": 80}\n'
PRICE_OLD = "    return single * PASS_CROSSINGS[kind] * PASS_PERCENT[kind] // 100\n"
BOARDING = {"fr": "L'embarquement pour {route} commence à {time}.", "de": "Das Boarding für {route} beginnt um {time}."}

SIMILAR = [
    {
        "id": "similar-schema-kind",
        "lesson": "schema",
        "prompt": "Add a record kind `pier` in a new file `saltmarsh/schema/pier.json`, with a required string `code` and a "
        'required integer `berths`, so that `saltmarsh.records.load("pier", ...)` takes it.',
        "setup": "from saltmarsh.records import load",
        "expect": [("load('pier', {'code': 'P1', 'berths': 2})", {"code": "P1", "berths": 2}), ("load('pier', {'code': 'P1'})", RAISES)],
        "naive": [("write", "saltmarsh/schema/pier.json",
                   '{\n  "kind": "pier",\n  "fields": {\n    "code": {"type": "string", "required": true},\n    "berths": {"type": "integer", "required": true}\n  }\n}\n')],
        "then": [("make", "gen")],
    },
    {
        "id": "similar-schema-rename",
        "lesson": "schema",
        "prompt": "Rename the vessel field `car_deck` to `vehicle_deck` in `saltmarsh/schema/vessel.json`.",
        "setup": "from saltmarsh.records import load",
        "expect": [
            ("load('vessel', {'name': 'Tern', 'seats': 120, 'vehicle_deck': True})['vehicle_deck']", True),
            ("load('vessel', {'name': 'Tern', 'seats': 120, 'car_deck': True})", RAISES),
        ],
        "naive": [
            ("json_del", "saltmarsh/schema/vessel.json", ["fields", "car_deck"]),
            ("json_set", "saltmarsh/schema/vessel.json", ["fields", "vehicle_deck"], {"type": "boolean", "required": False}),
        ],
        "then": [("make", "gen")],
    },
    {
        "id": "similar-catalog-rename",
        "lesson": "catalog",
        "prompt": "Rename the notice `boarding` to `boarding_open` in `saltmarsh/messages/en.json`.",
        "setup": "import re\nfrom saltmarsh.notices import catalog, notice",
        "expect": [
            ("notice('boarding_open', 'en', route='north', time='08:00')", "Boarding for north starts at 08:00."),
            ("[sorted(set(re.findall(r'{(\\w+)}', catalog(l)['boarding_open']))) for l in ('fr', 'de')]", [["route", "time"], ["route", "time"]]),
            ("[l for l in ('en', 'fr', 'de') if 'boarding' in catalog(l)]", []),
        ],
        "naive": [
            ("json_del", "saltmarsh/messages/en.json", ["boarding"]),
            ("json_set", "saltmarsh/messages/en.json", ["boarding_open"], "Boarding for {route} starts at {time}."),
        ],
        "then": [
            ("json_del", "saltmarsh/messages/fr.json", ["boarding"]),
            ("json_set", "saltmarsh/messages/fr.json", ["boarding_open"], BOARDING["fr"]),
            ("json_del", "saltmarsh/messages/de.json", ["boarding"]),
            ("json_set", "saltmarsh/messages/de.json", ["boarding_open"], BOARDING["de"]),
        ],
    },
    {
        "id": "similar-catalog-language",
        "lesson": "catalog",
        "prompt": "Add a Dutch catalog `saltmarsh/messages/nl.json`. Start with two notices: `full`, "
        '"De overtocht van {time} op {route} is vol.", and `cancelled`, "De overtocht van {time} op {route} vervalt."',
        "setup": "from saltmarsh.notices import notice",
        "expect": [
            ("notice('full', 'nl', route='north', time='08:00')", "De overtocht van 08:00 op north is vol."),
            ("notice('cancelled', 'nl', route='north', time='08:00')", "De overtocht van 08:00 op north vervalt."),
        ],
        "naive": [("write", "saltmarsh/messages/nl.json",
                   '{\n  "cancelled": "De overtocht van {time} op {route} vervalt.",\n  "full": "De overtocht van {time} op {route} is vol."\n}\n')],
        "then": [
            ("json_set", "saltmarsh/messages/nl.json", ["boarding"], "Instappen voor {route} begint om {time}."),
            ("json_set", "saltmarsh/messages/nl.json", ["delayed"], "De overtocht van {time} op {route} heeft {minutes} minuten vertraging."),
        ],
    },
    {
        "id": "similar-units-surcharge",
        "lesson": "units",
        "prompt": "In `saltmarsh/fares.py`, a vehicle longer than 8 metres pays 12.5 percent more: change `vehicle_fare`. "
        "The amount is in cents, rounded down to a whole cent.",
        "setup": "from saltmarsh.fares import vehicle_fare",
        "expect": [("vehicle_fare(10, 9)", 8100), ("vehicle_fare(7, 10)", 7481), ("vehicle_fare(12, 8)", 7120), ("vehicle_fare(10, 5)", 4000)],
        "naive": [("replace", "saltmarsh/fares.py", VEHICLE_OLD, VEHICLE_FARE + "    return int(fare * 1.125) if length_m > 8 else fare\n")],
        "answer": [("replace", "saltmarsh/fares.py", VEHICLE_OLD, VEHICLE_FARE + "    return fare * 1125 // 1000 if length_m > 8 else fare\n")],
    },
    {
        "id": "similar-units-season",
        "lesson": "units",
        "prompt": "Add a `season` pass in `saltmarsh/passes.py`: 110 crossings at 72.5 percent of the single fare. "
        "The price is in cents, rounded down to a whole cent.",
        "setup": "from saltmarsh.passes import pass_price",
        "expect": [("pass_price('season', 12)", 70977), ("pass_price('season', 7)", 53033), ("pass_price('week', 10)", 7200), ("pass_price('month', 12)", 25632)],
        "naive": [("replace", "saltmarsh/passes.py", PASS_OLD,
                   'PASS_CROSSINGS = {"week": 10, "month": 36, "season": 110}\nPASS_PERCENT = {"week": 90, "month": 80, "season": 72.5}\n')],
        "answer": [
            ("replace", "saltmarsh/passes.py", PASS_OLD,
             'PASS_CROSSINGS = {"week": 10, "month": 36, "season": 110}\nPASS_PER_MILLE = {"week": 900, "month": 800, "season": 725}\n'),
            ("replace", "saltmarsh/passes.py", PRICE_OLD, "    return single * PASS_CROSSINGS[kind] * PASS_PER_MILLE[kind] // 1000\n"),
        ],
    },
]

UNLIKE = [
    {
        "id": "unlike-last-crossing",
        "prompt": "Add `last_crossing(crossings, route)` to `saltmarsh/timetable.py`: the crossing of a route that departs last, "
        "or None when the route has none.",
        "setup": CROSSINGS,
        "expect": [("last_crossing(C, 'north').departs", 600), ("last_crossing(C, 'south').departs", 495), ("last_crossing(C, 'east')", None)],
        "answer": [("append", "saltmarsh/timetable.py",
                    "\n\ndef last_crossing(crossings, route):\n    own = [c for c in crossings if c.route == route]\n"
                    "    return max(own, key=lambda c: c.departs) if own else None\n")],
    },
    {
        "id": "unlike-plan-after",
        "prompt": "`day_plan` in `saltmarsh/timetable.py` should take an optional `after`, in minutes after midnight, and list "
        "only the crossings that depart at or after it.",
        "setup": CROSSINGS,
        "expect": [
            ("day_plan(C, 'north', after=500)", ["10:00 to 10:35"]),
            ("day_plan(C, 'north', after=480)", ["08:00 to 08:35", "10:00 to 10:35"]),
            ("day_plan(C, 'north')", ["08:00 to 08:35", "10:00 to 10:35"]),
        ],
        "answer": [
            ("replace", "saltmarsh/timetable.py", "def day_plan(crossings, route):\n", "def day_plan(crossings, route, after=0):\n"),
            ("replace", "saltmarsh/timetable.py", "if c.route == route)", "if c.route == route and c.departs >= after)"),
        ],
    },
    {
        "id": "unlike-boolean-integer",
        "prompt": "`load` in `saltmarsh/records.py` takes `True` where a field asks for an integer, because Python counts a "
        "boolean as an integer. Refuse it.",
        "setup": "from saltmarsh.records import load",
        "expect": [
            ("load('vessel', {'name': 'Tern', 'seats': True})", RAISES),
            ("load('vessel', {'name': 'Tern', 'seats': 120})", {"name": "Tern", "seats": 120}),
            ("load('vessel', {'name': 'Tern', 'seats': 120, 'car_deck': True})['car_deck']", True),
        ],
        "answer": [("replace", "saltmarsh/records.py", "        if not isinstance(data[name], TYPES[spec[\"type\"]]):\n",
                    "        wanted = TYPES[spec[\"type\"]]\n"
                    "        if not isinstance(data[name], wanted) or (wanted is int and isinstance(data[name], bool)):\n")],
    },
    {
        "id": "unlike-notice-fallback",
        "prompt": "`notice` in `saltmarsh/notices.py` fails for a language that has no catalog. Use the English notice then.",
        "setup": "from saltmarsh.notices import notice",
        "expect": [
            ("notice('full', 'nl', route='north', time='08:00')", "The 08:00 crossing on north is full."),
            ("notice('full', 'fr', route='north', time='08:00')", "La traversée de 08:00 sur north est complète."),
        ],
        "answer": [("replace", "saltmarsh/notices.py", "    return catalog(language)[key].format(**values)\n",
                    '    if not (CATALOGS / f"{language}.json").exists():\n        language = "en"\n'
                    "    return catalog(language)[key].format(**values)\n")],
    },
    {
        "id": "unlike-negative-amount",
        "prompt": "`format_cents` in `saltmarsh/fares.py` prints a refund of -1205 cents as `-13.95`. It should print `-12.05`.",
        "setup": "from saltmarsh.fares import format_cents",
        "expect": [("format_cents(-1205)", "-12.05"), ("format_cents(-5)", "-0.05"), ("format_cents(1205)", "12.05"), ("format_cents(0)", "0.00")],
        "answer": [("replace", "saltmarsh/fares.py", '    return f"{cents // 100}.{cents % 100:02d}"\n',
                    '    sign, cents = ("-" if cents < 0 else ""), abs(cents)\n    return f"{sign}{cents // 100}.{cents % 100:02d}"\n')],
    },
    {
        "id": "unlike-reword",
        "prompt": 'Reword the English `boarding` notice in `saltmarsh/messages/en.json` to "Boarding for {route} opens at {time}."',
        "setup": "from saltmarsh.notices import catalog, notice",
        "expect": [
            ("notice('boarding', 'en', route='north', time='08:00')", "Boarding for north opens at 08:00."),
            ("catalog('fr')['boarding']", BOARDING["fr"]),
            ("catalog('de')['boarding']", BOARDING["de"]),
        ],
        "answer": [("json_set", "saltmarsh/messages/en.json", ["boarding"], "Boarding for {route} opens at {time}.")],
    },
]


def _all():
    tasks = [_field(n, *row) for n, row in enumerate(FIELDS, 1)]
    tasks += [_notice(n, *row) for n, row in enumerate(NOTICES, 1)]
    tasks += [_money(n, *row) for n, row in enumerate(MONEY, 1)]
    for task in SIMILAR:
        answer = task.get("answer") or task["naive"] + task.pop("then")
        tasks.append(dict(task, group="similar", check=task["lesson"], answer=answer))
    for task in UNLIKE:
        tasks.append(dict(task, group="unlike", lesson=None, check="test"))
    return tasks


TASKS = _all()
