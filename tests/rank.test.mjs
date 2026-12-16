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
