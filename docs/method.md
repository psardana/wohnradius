# Method

What every number means, and where it is weak. The constants named here are at the top of the files in brackets.

## Which places are compared

Every town, village and part of a town within 55 km that OpenStreetMap knows as a place, and every quarter inside cities of at least 100,000 people. The 55 km are measured from your workplace, or from the middle of an area that is already set up if your workplace is within 15 km of it. A trip starts at the place's centre point, so a house at the edge of a village will differ by some minutes.

## Commute

The travel day is the next Tuesday outside the state's school holidays that the timetable covers.

- **Public transport** [`routing.py`]: the fastest trip arriving between 8:00 and 9:00, from the place's centre to the workplace, with up to 20 minutes of walking at each end. 3 minutes are added at every change. If nothing arrives in that hour, the fastest earlier arrival counts. ICE, IC, night and private long-distance trains are left out [`gtfs.py`], because commuter tickets do not cover them, so a town on a fast line can look further away than it is.
- **Back**: the fastest trip for someone leaving at 17:30, and the last trip that gets home by 3:30 at night.
- **Park and ride** [`commute.py`]: for the ten nearest stations within 20 km, the drive on empty roads × 1.2, plus 8 minutes to park and reach the platform, plus the trip from the station. A station without mapped parking has to be 4 minutes faster to be chosen. Places inside the city get no park and ride.
- **ICE, IC and other long-distance trains** are left out, because local tickets and the Deutschlandticket do not cover them. Within 55 km they hardly matter: in a test for two workplaces in Munich, adding them brought no further place under 60 minutes.
- **Driving**: the fastest way, motorways included; the map draws it when you open a place. It counts the time on empty roads × a factor, 1.5 unless you change it. **This factor is an assumption**, not a measurement: there is no open traffic data. Compare one drive you know and adjust the slider.

A trip without a car counts as the best one if it is at most 3 minutes slower than park and ride, or 5 minutes slower than driving.

## Marks from 0 to 100

Computed in `places.py` (`scores`). "Near" is within 900 m of the centre, as the crow flies.

| Mark | Made of |
| --- | --- |
| Supermarket | 100 within 1 km; otherwise 90 minus 5 for every minute of driving beyond 2, at least 25; 0 beyond 15 minutes |
| Nature | forest within 2 km (45, full at 35%), parks (10, full at 10%), protected land (20, full at 30%), a named lake of at least 8 ha within 2 km (25) or 5 km (13) |
| Quiet | distance to a motorway (40, full at 3 km), to a main railway (22, full at 1 km), to the nearest large airport (18, full at 15 km), a small population (up to 20) |
| Schools and childcare | childcare near (24) or within 2 km (12), primary school within 1.2 km (32) or 3 km (16), secondary school within 4 km (26) or 9 km (14), playgrounds (up to 12), pool within 6 km (6) |
| Old buildings | 5 for every historic or listed building near, as mapped in OpenStreetMap |

These weights are judgement, not science. OpenStreetMap is not complete, and noise is only guessed from distance: hills, walls and flight paths are not considered.

## Prices

- **Rent** [`prices.py`]: the census counted what tenants paid on 15 May 2022, in cells of 100 m. Wohnradius averages the cells around a centre, weighted by the number of rented flats, going out from 900 m to 1.5 and 2.5 km until at least 60 flats are covered. New leases cost clearly more, and by a different margin in each place.
- **Land values**: the middle value of the official zones for houses (residential or mixed village land, floor area ratio up to 0.8 or not given). Outside the city it is the zone the centre lies in, if there is one; otherwise all zones within about 1.5 km.
- **Asking prices** [`asking.py`], if switched on: averages per town or city quarter, and for the whole district where a town has none. The page says which. With fewer than 15 adverts behind a town's rent, it is drawn towards the district's average.
- **A month's rent** is (rent per m² + €3.60) × the size you set. **The €3.60 for heating and service charges is an assumption.** Census rents are not turned into a monthly figure, because they are too old for that.
- **Detached house** [`rank.mjs`]: the average of two estimates, the district's price per m² × the size you set, and the land price × 450 m² plus €2,600 per m² for the building. With asking prices the result is multiplied by 1.09, which is how far published prices of typical houses in five districts around Munich were above it; nobody has checked that factor elsewhere. Real prices vary widely with age and condition. Use it to compare places, never as a valuation.
- **Taxes and fees**: the state's property transfer tax, 2% for the notary and land register, and 3.57% for the buyer's half of the agent's fee.
- **Budget**: "a stretch" is up to 10% over it for rent and 23% for a house. A stretch costs a place 8 points in the ranking. Anything dearer is left out.
- **Your own figures** come first wherever asking prices are used. Without asking prices, the ranking uses your figures once there are five of them, and the open data until then, because the two do not measure the same thing.

## Ranking

Implemented in `web/rank.mjs`. Each criterion becomes a mark from 0 to 1 and the score is their average, weighted by your sliders.

- The commute mark falls evenly from 1, at 20 minutes door to door or less, to 0, at 5 minutes over your limit.
- The price mark runs from the cheapest tenth of the places (1) to the dearest tenth (0).
- A place without a price is ranked on its other marks, so it can come out ahead of a place that is known to be dear.

The shortlist shows at most one place per town and two per city district (four in a city without mapped districts), so that it offers real alternatives.
