// Endgame types: schema evolution of game_moves from schema_version 1 to 2.
// Version 2 adds one field, endgame: the material left in the final position, or null when the game did not
// reach an endgame (rules and families: database/importer/endgames.py).
//   endgame: null | {family, type, white, black}
//     white, black  material signature of each side, "KRPP": K, then Q R B N, then one P per pawn
//     type          both signatures, stronger side first ("KRPP v KRP")
//     family        one of the 15 names below ("Rook endgame")
//
// What this file does, in order:
//   1. collMod: the validator now accepts BOTH versions. A version 1 document is valid exactly as before and
//      may not carry endgame; a version 2 document must carry it. validationLevel stays strict and
//      additionalProperties stays false. collMod changes collection metadata only: no document is read or
//      rewritten, so every stored (version 1) document stays valid and the application keeps working.
//   2. Two indexes, built in one pass over the collection (about 25 s on 1M games, mostly reading):
//      endgame_family_type   {endgame.family, endgame.type, _id}, partial: only documents with an endgame.
//                            Serves the counts per family and type (covered) and the paged game lists
//                            (equality on family or family + type, then range on type/_id in index order).
//      schema_v1_pending     {schema_version, _id}, partial: only version 1 documents. The work list of the
//                            backfill and an instant "how many are left" count; it empties as documents are
//                            upgraded and stays empty afterwards (importers and uploads write version 2).
// It rewrites no document. Existing documents are upgraded afterwards, online, by
// database/importer/backfill_endgames.py; until it finishes both versions coexist and readers treat a
// missing endgame as "not labelled yet".
// Repeatable: collMod and createIndexes with the same definitions change nothing the second time.
// Run: mongosh "mongodb://localhost:27017/chessmaster" --file database/mongodb/migrations/006_endgame_types.js
const name = "game_moves";
const info = db.getCollectionInfos({name})[0];
if (!info) throw new Error("Apply 001_initial_collections.js first.");

const FAMILIES = [
    "Pawn endgame", "Pieces v lone king", "Pieces v pawns",
    "Queen endgame", "Queen v rook", "Queen v minor piece", "Queen and pieces",
    "Rook endgame", "Rook v minor piece", "Rook and minor pieces",
    "Opposite-coloured bishops", "Same-coloured bishops", "Knight endgame", "Bishop v knight", "Minor piece endgame"
];

// Unchanged from 001
const integer = {bsonType: ["int", "long"]};
const nonblank = {bsonType: "string", pattern: "\\S"};
const move = {
    bsonType: "object",
    additionalProperties: false,
    required: ["ply", "move_number", "color", "san", "uci", "position_before"],
    properties: {
        ply: {...integer, minimum: 1},
        move_number: {...integer, minimum: 1},
        color: {enum: ["white", "black"]},
        san: nonblank,
        uci: {bsonType: "string", pattern: "^[a-h][1-8][a-h][1-8][qrbn]?$"},
        position_before: nonblank,
        clock_ms: {bsonType: ["int", "long", "null"], minimum: 0}
    }
};
const contiguousMoves = {
    $cond: [
        {$isArray: "$moves"},
        {$eq: [
            {$map: {input: "$moves", as: "move", in: "$$move.ply"}},
            {$range: [1, {$add: [{$size: "$moves"}, 1]}]}
        ]},
        false
    ]
};

// New in version 2
const signature = {bsonType: "string", pattern: "^KQ*R*B*N*P*$"};
const endgame = {
    bsonType: "object",
    additionalProperties: false,
    required: ["family", "type", "white", "black"],
    properties: {
        family: {enum: FAMILIES},
        type: {bsonType: "string", pattern: "^KQ*R*B*N*P* v KQ*R*B*N*P*$"},
        white: signature,
        black: signature
    }
};
const movesSchema = {
    bsonType: "object",
    additionalProperties: false,
    required: ["_id", "schema_version", "content_hash", "initial_fen", "original_pgn", "moves"],
    properties: {
        _id: nonblank,
        schema_version: {bsonType: "int", enum: [1, 2]},
        content_hash: {bsonType: "string", pattern: "^[0-9a-f]{64}$"},
        initial_fen: nonblank,
        original_pgn: nonblank,
        source_headers: {bsonType: "object", additionalProperties: {bsonType: "string"}},
        moves: {bsonType: "array", items: move},
        endgame: {oneOf: [{bsonType: "null"}, endgame]}
    },
    // Exactly one of the two document versions
    oneOf: [
        {properties: {schema_version: {enum: [1]}}, not: {required: ["endgame"]}},
        {properties: {schema_version: {enum: [2]}}, required: ["endgame"]}
    ]
};

const result = db.runCommand({
    collMod: name,
    validator: {$and: [{$jsonSchema: movesSchema}, {$expr: contiguousMoves}]},
    validationLevel: "strict",
    validationAction: "error"
});
if (!result.ok) throw new Error(`Could not update ${name}: ${JSON.stringify(result)}`);
print("game_moves validator now accepts schema_version 1 (no endgame) and 2 (endgame required).");

const started = Date.now();
const built = db.runCommand({createIndexes: name, indexes: [
    {key: {"endgame.family": 1, "endgame.type": 1, _id: 1}, name: "endgame_family_type",
     partialFilterExpression: {"endgame.family": {$exists: true}}},
    {key: {schema_version: 1, _id: 1}, name: "schema_v1_pending",
     partialFilterExpression: {schema_version: 1}}
]});
if (!built.ok) throw new Error(`Could not create the indexes: ${JSON.stringify(built)}`);
print(`Indexes endgame_family_type and schema_v1_pending ready (${Math.round((Date.now() - started) / 1000)} s).`);

const pending = db.game_moves.countDocuments({schema_version: 1}, {hint: "schema_v1_pending"});
print(pending
    ? `${pending} documents are on schema_version 1. Run database/importer/backfill_endgames.py to upgrade them.`
    : "No document is on schema_version 1: nothing to backfill.");
