# Satellite Collision Detection (TLE-based)

Predicts close approaches between the ISS and every tracked object over the next 3 days.

## Run order (from the project folder)
```
python -m data.download
python -m data.build_catalog
python -m data.check_iss
python -m screening.screen
```

## Handoffs
| File | From → To | Contains |
|---|---|---|
| data/positions.py | Member 1 → Member 2 | get_positions(), plus data/catalog.csv (ID, name, epoch, perigee, apogee, radius) |
| events.csv | Member 2 → Member 3 | secondary ID, TCA, miss distance (km), relative speed (km/s) |
| events_scored.csv | Member 3 → Member 4 | same rows plus Pc and tier |