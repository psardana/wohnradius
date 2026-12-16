# Method

What every number means, and where it is weak. The constants named here are at the top of the files in brackets.

## Which places are compared

Every town, village and part of a town within 55 km of the city centre that OpenStreetMap knows as a place, and every quarter inside the city. A trip starts at the place's centre point, so a house at the edge of a village will differ by some minutes.

## Commute

The travel day is the next Tuesday outside the state's school holidays that the timetable covers.

- **Public transport** [`routing.py`]: the fastest trip arriving between 8:00 and 9:00, from the place's centre to the workplace, with up to 20 minutes of walking at each end. 3 minutes are added at every change. If nothing arrives in that hour, the fastest earlier arrival counts. ICE, IC, night and private long-distance trains are left out [`gtfs.py`], because commuter tickets do not cover them, so a town on a fast line can look further away than it is.
- **Back**: the fastest trip for someone leaving at 17:30, and the last trip that gets home by 3:30 at night.
- **Park and ride** [`commute.py`]: for the ten nearest stations within 20 km, the drive on empty roads × 1.2, plus 8 minutes to park and reach the platform, plus the trip from the station. A station without mapped parking has to be 4 minutes faster to be chosen. Places inside the city get no park and ride.
- **Driving**: the time on empty roads × a factor, 1.5 unless you change it. **This factor is an assumption**, not a measurement: there is no open traffic data. Compare one drive you know and adjust the slider.

A trip without a car counts as the best one if it is at most 3 minutes slower than park and ride, or 5 minutes slower than driving.

## Marks from 0 to 100

Computed in `places.py` (`scores`). "Near" is within 900 m of the centre, as the crow flies.

| Mark | Made of |
| --- | --- |
| Supermarket | 100 within 1 km; otherwise 90 minus 5 for every minute of driving beyond 2, at least 25; 0 beyond 15 minutes |
| Nature | forest within 2 km (45, full at 35%), parks (10, full at 10%), protected land (20, full at 30%), a named lake of at least 8 ha within 2 km (25) or 5 km (13) |
| Quiet | distance to a motorway (40, full at 3 km), to a main railway (22, full at 1 km), to the airport (18, full at 15 km), a small population (up to 20) |
| Schools and childcare | childcare near (24) or within 2 km (12), primary school within 1.2 km (32) or 3 km (16), secondary school within 4 km (26) or 9 km (14), playgrounds (up to 12), pool within 6 km (6) |
| Old buildings | 5 for every historic or listed building near, as mapped in OpenStreetMap |

These weights are judgement, not science. OpenStreetMap is not complete, and noise is only guessed from distance: hills, walls and flight paths are not considered.

## Prices

- **Rent** [`prices.py`]: the census counted what tenants paid on 15 May 2022, in cells of 100 m. Wohnradius averages the cells around a centre, weighted by the number of rented flats, going out from 900 m to 1.5 and 2.5 km until at least 60 flats are covered. New leases cost clearly more, and by a different margin in each place.
- **Land values**: the middle value of the official zones for houses (residential or mixed village land, floor area ratio up to 0.8 or not given). Outside the city it is the zone the centre lies in, if there is one; otherwise all zones within about 1.5 km.
- **Detached house**: land value × 450 m² plus 140 m² × €2,600 for the building [`rank.mjs`]. Real prices vary widely with age and condition. Use it to compare places, never as a valuation.
- **Your own figures** replace the open ones in the ranking once there are at least five of them, for rent and for buying separately. Both kinds are never mixed in one ranking. With fewer, they are shown on the place but not ranked.

## Ranking

Implemented in `web/rank.mjs`. Each criterion becomes a mark from 0 to 1 and the score is their average, weighted by your sliders.

- The commute mark falls evenly from 1, at 20 minutes door to door or less, to 0, at 5 minutes over your limit.
- The price mark runs from the cheapest tenth of the places (1) to the dearest tenth (0).
- A place without a price is ranked on its other marks, so it can come out ahead of a place that is known to be dear.

The shortlist shows at most one place per town and two per city district, so that it offers real alternatives.
