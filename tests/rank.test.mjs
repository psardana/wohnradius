import assert from 'node:assert/strict';
import { test } from 'node:test';
import * as rank from '../web/rank.mjs';

const trip = (t, first = 'SUBURBAN') => ({ t, legs: [{ m: 'WALK', min: 3 }, { m: first }] });
const place = (id, extra = {}) => ({
  id, name: 'P' + id, town: 'T' + id, district: 'D', kind: 'village', type: 'urban', city: false, price: { rent: 10 },
  nb: { supermarket_m: 300, supermarket_drive: 1 }, scores: { shops: 100, nature: 50, quiet: 50, family: 50, historic: 0 }, ...extra,
});

test('a trip without a car wins if it is only a little slower', () => {
  const o = { ...rank.defaults('buy') };
  assert.deepEqual(rank.best({ pt: trip(42), pr: { t: 40 } }, o), { t: 42, mode: 'transit' });
  assert.deepEqual(rank.best({ pt: trip(45), pr: { t: 40 } }, o), { t: 40, mode: 'pr' });
  assert.deepEqual(rank.best({ pt: trip(45), car: { free: 20 } }, o), { t: 30, mode: 'drive' });
  assert.equal(rank.best({ pt: trip(45) }, { ...o, modes: ['drive'] }), null);
  assert.equal(rank.best(undefined, o), null);
});

test('trips that start with a bus can be left out', () => {
  const o = { ...rank.defaults('rent'), noBus: true };
  assert.equal(rank.best({ pt: trip(20, 'BUS') }, o), null);
  assert.equal(rank.best({ pt: trip(20) }, o).t, 20);
});

test('time limits', () => {
  assert.deepEqual([40, 41, 50, 51].map((t) => rank.status({ t }, 40)), ['ok', 'near', 'near', 'far']);
});

test('missing data is left out of the score, not counted as bad', () => {
  const w = { commute: 1, price: 1 };
  assert.equal(rank.score({ commute: 0.8, price: null }, w), 80);
  assert.equal(rank.score({ commute: 0.8, price: 0 }, w), 40);
  assert.equal(rank.score({ commute: 0.8, price: 0.2 }, { commute: 0, price: 0 }), 0);
});

test('your own prices are never mixed with the open ones', () => {
  const places = [1, 2, 3, 4, 5].map((i) => place(i, { price: { rent: 5, own_rent: 10 + i } })).concat(place(6));
  const scale = rank.priceScale(places, 'rent');
  assert.equal(scale.source, 'own');
  assert.equal(rank.marks(places[5], { t: 30 }, 'rent', rank.defaults('rent'), scale).price, null);
  assert.equal(rank.priceScale([place(1)], 'rent'), null);
});

test('a few own prices leave the open ones in charge', () => {
  const places = [1, 2, 3, 4, 5, 6].map((i) => place(i, { price: { rent: 5 + i, ...(i < 3 ? { own_rent: 30 } : {}) } }));
  const scale = rank.priceScale(places, 'rent');
  assert.equal(scale.source, 'census');
  assert.equal(rank.marks(places[0], { t: 30 }, 'rent', rank.defaults('rent'), scale).price, 1);
  assert.ok(rank.passes(places[0], 'rent', { ...rank.defaults('rent'), maxPrice: 9 }, scale.source));
});

test('places without any price are still ranked', () => {
  const places = [place(1), place(2)];
  const r = rank.evaluate(places, { 1: { pt: trip(20) }, 2: { pt: trip(35) } }, 'buy', rank.defaults('buy'));
  assert.deepEqual(rank.shortlist(r).map((x) => x.place.id), [1, 2]);
});

test('the shortlist shows one place per town and two per city district', () => {
  const many = [1, 2, 3].map((i) => place(i, { town: 'Same' })).concat([4, 5, 6].map((i) => place(i, { city: true, type: 'city', kind: 'suburb', town: 'Mitte' })));
  const times = Object.fromEntries(many.map((p) => [p.id, { pt: trip(20) }]));
  const top = rank.shortlist(rank.evaluate(many, times, 'rent', rank.defaults('rent')));
  assert.equal(top.filter((r) => !r.place.city).length, 1);
  assert.equal(top.filter((r) => r.place.city).length, 2);
});

test('filters', () => {
  const o = rank.defaults('rent');
  assert.ok(rank.passes(place(1), 'rent', o));
  assert.ok(!rank.passes(place(1), 'rent', { ...o, maxPrice: 9 }));
  assert.ok(!rank.passes(place(1), 'rent', { ...o, types: ['city'] }));
  assert.ok(!rank.passes(place(1, { nb: { supermarket_m: 4000, supermarket_drive: 16 } }), 'rent', o));
});

test('asking prices come first, and your own figure replaces one', () => {
  const places = [1, 2, 3, 4, 5, 6].map((i) => place(i, { price: { rent: 8, ask_rent: 10 + i, ...(i === 1 && { own_rent: 25 }) } }));
  assert.equal(rank.priceSource(places, 'rent'), 'asking');
  assert.deepEqual(rank.priceOf(places[0], 'rent', 'asking'), { value: 25, source: 'own', wide: false });
  assert.equal(rank.priceOf(places[1], 'rent', 'asking').value, 12);
  assert.equal(rank.priceOf(place(9), 'rent', 'asking'), null);
});

test('a budget keeps a stretch and drops what is over it', () => {
  const o = { ...rank.defaults('rent'), budget: 1500, size: 75 };
  const at = (rent) => rank.passes(place(1, { price: { ask_rent: rent } }), 'rent', o, 'asking');
  assert.deepEqual([at(16), at(17.5), at(19)], [true, true, false]);
  assert.deepEqual([1500, 1650, 1651].map((t) => rank.verdict(t, 1500, 'rent')), ['fits', 'stretch', 'over']);
  assert.equal(rank.verdict(1500, null, 'rent'), null);
  // census rents are years old, so a budget for today says nothing about them
  assert.equal(rank.cost({ value: 9, source: 'census' }, 'rent', 75), null);
});

test('house estimates and the costs of buying', () => {
  const both = rank.house({ ask_house: 6000, ask_land: 1000 }, 140);
  assert.equal(Math.round(both.value), Math.round((1.09 * (6000 * 140 + 1000 * 450 + 2600 * 140)) / 2));
  assert.equal(rank.house({ land: 200 }).source, 'land');
  assert.equal(rank.house({}), null);
  assert.equal(Math.round(rank.purchaseCosts(1000000, 'Bayern').total), 90700);
  assert.equal(rank.purchaseCosts(1, 'Tirol'), null);
});

test('cafes and restaurants can be required', () => {
  const p = place(1);
  assert.equal(rank.passes(p, 'rent', { ...rank.defaults('rent'), minOut: 1 }), false);
  assert.equal(rank.passes({ ...p, nb: { ...p.nb, cafe: 1, restaurant: 2 } }, 'rent', { ...rank.defaults('rent'), minOut: 3 }), true);
});

test('a trip is drawn with its waiting time', () => {
  const pt = { t: 40, legs: [{ m: 'WALK', min: 5 }, { m: 'BUS', line: '7', min: 10 }, { m: 'WALK', min: 2 }, { m: 'REGIONAL_RAIL', line: 'S3', min: 15 }] };
  const parts = rank.pieces({ pt }, 'transit');
  assert.deepEqual(parts.map((x) => x.kind), ['walk', 'bus', 'walk', 'wait', 'sbahn']);
  assert.equal(parts.reduce((n, x) => n + x.min, 0), 40);
  assert.deepEqual(rank.pieces({ pr: { t: 30, drive: 8, train: 14 } }, 'pr').map((x) => x.min), [8, 8, 14]);
});
