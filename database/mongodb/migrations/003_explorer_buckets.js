// Position explorer: precomputed counts for common positions (bucket and computed patterns).
// One document per (position, rating band) with exact cells and rolled-up sums, plus one head document per
// precomputed position. Filled by database/importer/build_explorer.py, kept current by the backend on upload,
// edit and delete. Field meanings are in database/importer/explorer_cells.py.
const name = "explorer_buckets";
if (db.getCollectionInfos({name}).length !== 0) {
    throw new Error(`Collection ${name} already exists. Review its schema before continuing.`);
}
const count = {bsonType: ["int", "long"], minimum: 0};
const timeClass = {enum: [null, "bullet", "blitz", "rapid", "classical"]};
const move = {bsonType: ["string", "null"], pattern: "^[a-h][1-8][a-h][1-8][qrbn]?$"};
const sum = {
    bsonType: "object",
    additionalProperties: false,
    required: ["m", "t", "a", "n", "w", "d", "l"],
    properties: {m: move, t: timeClass, a: {bsonType: "bool"}, n: count, w: count, d: count, l: count}
};
const cell = {
    bsonType: "object",
    additionalProperties: false,
    required: ["m", "t", "a", "r", "n", "w", "d", "l"],
    properties: {...sum.properties, r: {bsonType: ["int", "long", "null"], minimum: 0}}
};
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
            _id: {properties: {b: {bsonType: ["int", "long"], minimum: -1}}},
            cells: {bsonType: "array", items: cell}, sums: {bsonType: "array", items: sum}}},
        {required: ["games", "built_at"], properties: {
            _id: {properties: {b: {enum: ["head"]}}},
            games: count, built_at: {bsonType: "date"}}}
    ]
}};
const result = db.createCollection(name, {validator, validationLevel: "strict", validationAction: "error",
                                          collation: {locale: "simple"}});
if (!result.ok) throw new Error(`Could not create ${name}: ${JSON.stringify(result)}`);
print(`Created ${name}. Run database/importer/build_explorer.py to fill it.`);
