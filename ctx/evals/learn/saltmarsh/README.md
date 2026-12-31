# saltmarsh

Saltmarsh plans ferry crossings: timetables, fares, season passes and the notices shown to passengers. It is an invented project, written for the ctx learning eval. It needs Python 3.9 or later and nothing else.

```python
from saltmarsh.fares import crossing_fare
from saltmarsh.timetable import Crossing, next_crossing

print(crossing_fare(distance_km=12, passengers=2))
```

- `saltmarsh/` holds the library.
- `saltmarsh/schema/` describes the records the library loads; `saltmarsh/gen/` is written from it by `make gen`.
- `saltmarsh/messages/` holds the passenger notices, one file per language.
- `tools/` holds the scripts behind the `make` targets.
- `tests/` holds the unit tests.

Run `make test` before you open a request.
