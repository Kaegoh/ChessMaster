// Endgame types: document schema evolution in MongoDB, and the queries behind /games/endgames.
// game_moves documents gained one field, endgame (the material left in the final position), and moved from
// schema_version 1 to 2: a validator change (migration 006), then an online backfill
// (database/importer/backfill_endgames.py) during which both versions coexisted. The application runs the
// same queries from backend/app/endgames.py (GET /api/endgames and GET /api/endgames/games).
//
// Run the demo from the project folder (read only):
//   mongosh "mongodb://localhost:27017/chessmaster" --quiet --file queries/mongo_endgames.js
// Or load it and call the functions yourself:
//   mongosh "mongodb://localhost:27017/chessmaster"
//   > var NO_DEMO = true; load("queries/mongo_endgames.js")
//   > db.game_moves.aggregate(endgameCountsPipeline(5), {hint: "endgame_family_type"})
//   > endgamePage("Rook endgame", "KRPP v KRP", null, 5)
//
// 1. THE VALIDATOR CHANGE (what database/mongodb/migrations/006_endgame_types.js runs; shown, not run here).
//    Before: schema_version enum [1] and additionalProperties: false, so a document with endgame was rejected.
//    After: both versions are valid, and nothing in between. collMod changes metadata only: it reads and
//    rewrites no document.
//
//      db.runCommand({collMod: "game_moves", validationLevel: "strict", validationAction: "error",
//        validator: {$and: [{$jsonSchema: {
//          bsonType: "object", additionalProperties: false,
//          required: ["_id", "schema_version", "content_hash", "initial_fen", "original_pgn", "moves"],
//          properties: {
//            ...,                                              // the version 1 fields, unchanged
//            schema_version: {bsonType: "int", enum: [1, 2]},
//            endgame: {oneOf: [{bsonType: "null"}, {
//              bsonType: "object", additionalProperties: false, required: ["family", "type", "white", "black"],
//              properties: {family: {enum: [/* 15 names */]}, type: {bsonType: "string", pattern: "^KQ*R*B*N*P* v KQ*R*B*N*P*$"},
//                           white: {bsonType: "string", pattern: "^KQ*R*B*N*P*$"}, black: {...}}}]}
//          },
//          oneOf: [
//            {properties: {schema_version: {enum: [1]}}, not: {required: ["endgame"]}},   // old documents, as they are
//            {properties: {schema_version: {enum: [2]}}, required: ["endgame"]}           // new documents
//          ]}}, {$expr: /* plies are 1..n, unchanged */}]}})
//
//    The backfill then upgrades one document with one atomic update, so no document is ever half upgraded:
//      db.game_moves.updateOne({_id: id, schema_version: 1}, {$set: {schema_version: 2, endgame: value}})

const ENDGAME_INDEX = "endgame_family_type";   // {endgame.family, endgame.type, _id}, only documents with an endgame
const PENDING_INDEX = "schema_v1_pending";     // {schema_version, _id}, only documents still on version 1

// 2. DOCUMENTS BY VERSION. Both counts are answered by partial indexes without reading a document.
function endgameVersions() {
    const total = db.game_moves.estimatedDocumentCount();
    const v1 = db.game_moves.countDocuments({schema_version: 1}, {hint: PENDING_INDEX});
    const labelled = db.game_moves.countDocuments({"endgame.family": {$gte: ""}}, {hint: ENDGAME_INDEX});
    return {documents: total, version_1: v1, version_2: total - v1, with_endgame: labelled};
}

// 3. COUNTS: games per family, the number of exact types in each and its most common types.
//    The $match is "family is a string" written as a range, so the index keys answer it and the first
//    $group reads the index only. {$exists: true} selects the same documents but makes MongoDB fetch each
//    one: 20 s instead of 0.2 s on 1M games.
function endgameCountsPipeline(typesShown = 12) {
    return [
        {$match: {"endgame.family": {$gte: ""}}},
        {$group: {_id: {family: "$endgame.family", type: "$endgame.type"}, games: {$sum: 1}}},
        {$group: {
            _id: "$_id.family",
            games: {$sum: "$games"},
            typeCount: {$sum: 1},
            types: {$topN: {n: typesShown, sortBy: {games: -1, "_id.type": 1},
                            output: {type: "$_id.type", games: "$games"}}}
        }},
        {$sort: {games: -1}}
    ];
}

// 4. LISTING: one page of game ids of a family, or of one exact type, in index order (type, then _id).
//    The page is the part of the index between two keys, so it costs limit + 1 keys wherever it starts and
//    reads no document. `after` is the {type, id} of the last game of the page before, or null.
function endgamePageCursor(family, type, after, limit = 25) {
    const low = {"endgame.family": family, "endgame.type": after ? after.type : (type || ""), _id: after ? after.id : ""};
    const high = {"endgame.family": family, "endgame.type": type || MaxKey(), _id: MaxKey()};
    return db.game_moves.find({}, {_id: 1, "endgame.type": 1}).hint(ENDGAME_INDEX).min(low).max(high).limit(limit + 1);
}
function endgamePage(family, type, after, limit = 25) {
    // min is inclusive, so the game the cursor names comes back first and is dropped
    return endgamePageCursor(family, type, after, limit).toArray()
        .filter((doc) => !after || doc._id !== after.id || doc.endgame.type !== after.type).slice(0, limit)
        .map((doc) => ({id: doc._id, type: doc.endgame.type}));
}

if (typeof NO_DEMO === "undefined") {
    const indexes = db.game_moves.getIndexes().map((index) => index.name);
    if (!indexes.includes(ENDGAME_INDEX) || !indexes.includes(PENDING_INDEX)) {
        print("Apply database/mongodb/migrations/006_endgame_types.js first.");
        quit(1);
    }
    print("Documents by schema version:");
    printjson(endgameVersions());

    print("\nOne version 2 document (the fields a game card reads):");
    printjson(db.game_moves.findOne({"endgame.family": "Rook endgame"}, {schema_version: 1, endgame: 1, moves: {$slice: -1}}, {hint: ENDGAME_INDEX}));

    let started = Date.now();
    const families = db.game_moves.aggregate(endgameCountsPipeline(3), {hint: ENDGAME_INDEX}).toArray();
    print(`\nGames per endgame family, with the three most common types (${Date.now() - started} ms):`);
    for (const f of families) {
        print(`  ${String(f.games).padStart(7)}  ${f._id.padEnd(26)} ${String(f.typeCount).padStart(5)} types   `
            + f.types.map((t) => `${t.type} ${t.games}`).join(", "));
    }
    const plan = db.game_moves.explain("executionStats").aggregate(endgameCountsPipeline(3), {hint: ENDGAME_INDEX});
    const stats = (plan.stages ? plan.stages[0].$cursor : plan).executionStats;
    print(`  explain: ${stats.totalKeysExamined} index keys, ${stats.totalDocsExamined} documents examined`);

    const first = endgamePage("Rook endgame", "KRPP v KRP", null, 5);
    const last = first[first.length - 1];
    print("\nRook endgame, KRPP v KRP: first page of 5, then the page after it:");
    printjson(first.map((g) => g.id));
    if (last) {
        printjson(endgamePage("Rook endgame", "KRPP v KRP", last, 5).map((g) => g.id));
        const page = endgamePageCursor("Rook endgame", "KRPP v KRP", last, 5).explain("executionStats").executionStats;
        print(`  explain: ${page.totalKeysExamined} index keys, ${page.totalDocsExamined} documents examined, ${page.executionTimeMillis} ms`);
    }
    const count = db.game_moves.explain("executionStats").count({"endgame.family": "Rook endgame"}, {hint: ENDGAME_INDEX});
    print(`\nTotal of a family (COUNT_SCAN): ${count.executionStats.totalKeysExamined} index keys, `
        + `${count.executionStats.totalDocsExamined} documents, ${count.executionStats.executionTimeMillis} ms`);
}
