// Position explorer: cells and sums become objects keyed by their dimensions ("m|t|a|r" and "m|t|a"), so the
// backend keeps counts current with plain atomic $inc updates (about 1 ms on the largest documents, against
// 40 to 200 ms for array pipeline updates). The documents are derived data: this migration removes documents in the
// old array shape, and database/importer/build_explorer.py rebuilds them.
const name = "explorer_buckets";
if (db.getCollectionInfos({name}).length !== 1) {
    throw new Error(`Apply 003_explorer_buckets.js first (${name} is missing).`);
}
const count = {bsonType: ["int", "long"], minimum: 0};
// Structure only: the cell fields come from one code path (explorer_cells.py) and the builder checks every
// count against PostgreSQL. A per-cell schema would be checked over all cells of a document on each update
// (23 ms against 0.5 ms on the largest document).
const cells = {bsonType: "object"};
const sums = {bsonType: "object"};
const validator = {$jsonSchema: {
    bsonType: "object",
    required: ["_id"],
    properties: {
        _id: {
            bsonType: "object",
            additionalProperties: false,
            required: ["p", "b"],
            properties: {p: {bsonType: "string", pattern: "\\S"}, b: {bsonType: ["int", "long", "string"]}}
        }
    },
    oneOf: [
        {required: ["cells", "sums"], properties: {
            _id: {properties: {b: {bsonType: ["int", "long"], minimum: -1}}}, cells, sums}},
        {required: ["games", "built_at"], properties: {
            _id: {properties: {b: {enum: ["head"]}}},
            games: count, built_at: {bsonType: "date"}}}
    ]
}};
// Documents in the 003 array shape mean the collection has not been rebuilt since: clear all of it, head
// documents included, so no position reads as precomputed until the rebuild
const stale = db[name].countDocuments({cells: {$type: "array"}}, {limit: 1}) > 0;
const removed = stale ? db[name].deleteMany({}).deletedCount : 0;
const result = db.runCommand({collMod: name, validator, validationLevel: "strict", validationAction: "error"});
if (!result.ok) throw new Error(`Could not update ${name}: ${JSON.stringify(result)}`);
print(`Updated ${name} (removed ${removed} derived documents). Run database/importer/build_explorer.py to fill it.`);
