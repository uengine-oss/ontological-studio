// Test data for og_mongodb_fdw (scripts/test-connectors.sh): mixed types on purpose (mixed: text and number).
db = db.getSiblingDB('plant');
db.equipment.drop(); db.reading.drop();
db.equipment.insertMany([
  {_id: 1, name: '변압기 A', site: '서울', installed: ISODate('2024-01-15'), capacity: NumberDecimal('1500.50'), active: true, spec: {kv: 154, phases: [1, 2, 3]}, tags: ['a', 'b']},
  {_id: 2, name: '변압기 B', site: '부산', installed: ISODate('2023-11-02T10:00:00.123Z'), capacity: NumberDecimal('900.00'), active: false, spec: {kv: 22.9}},
  {_id: 3, name: 'Switch-03', site: '서울', installed: ISODate('2022-05-20'), capacity: NumberDecimal('120.25'), active: true, mixed: 'abc'},
  {_id: 4, name: 'ups_04', site: null, active: false, mixed: 5}
]);
var docs = [];
for (var i = 0; i < 20000; i++) docs.push({equipment_id: 1 + i % 3, ts: new Date(Date.UTC(2024, 5, 1) + i * 60000), value: i * 0.5, note: i % 1000 == 0 ? '점검' : null});
db.reading.insertMany(docs);
db.reading.insertOne({_id: ObjectId('65a1b2c3d4e5f60718293a4b'), equipment_id: 9, ts: new Date(), value: 1});
