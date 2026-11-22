// Opening explorer, "average cost" of a move: one document per (position, move) with what the move cost its
// mover on average in the engine-analysed games that played it. Derived data: filled and refreshed by
// database/importer/build_move_quality.py, an aggregation pipeline over game_analysis and game_moves that ends
// in $merge (backend/app/analysis.py move_quality_pipeline; queries/mongo_move_quality.js is the mongosh
// version). Nothing else writes to it, and the explorer works without it.
//   _id.p  position key, as game_moves.moves.position_before      _id.m  the move in UCI
//   games  analysed games that played the move here with a judged loss (each game once)
//   avg_loss  mean win-chance points lost by the mover, 0 to 100   avg_cp_loss  mean centipawns lost
//   inaccuracies, mistakes, blunders  games whose move lost >= 5, >= 10, >= 15 points (each in one class)
// The explorer reads by _id ({p, m} pairs of the listed moves), so the _id index is the only index.
// Not repeatable: it refuses to run when the collection exists. To start over, drop move_quality (it holds
// derived data only), apply this file and run the builder.
const name = "move_quality";
if (db.getCollectionInfos({name}).length !== 0) {
    throw new Error(`Collection ${name} already exists. Review its schema before continuing.`);
}
const count = {bsonType: ["int", "long"], minimum: 0};
const validator = {$and: [
    {$jsonSchema: {
        bsonType: "object",
        additionalProperties: false,
        required: ["_id", "san", "games", "avg_loss", "avg_cp_loss", "inaccuracies", "mistakes", "blunders", "built_at"],
        properties: {
            _id: {
                bsonType: "object",
                additionalProperties: false,
                required: ["p", "m"],
                properties: {
                    p: {bsonType: "string", pattern: "\\S"},
                    m: {bsonType: "string", pattern: "^[a-h][1-8][a-h][1-8][qrbn]?$"}
                }
            },
            san: {bsonType: "string", pattern: "\\S"},
            games: {bsonType: ["int", "long"], minimum: 1},
            avg_loss: {bsonType: ["double", "int", "long"], minimum: 0, maximum: 100},
            avg_cp_loss: {bsonType: ["double", "int", "long"], minimum: 0, maximum: 2000},
            inaccuracies: count,
            mistakes: count,
            blunders: count,
            built_at: {bsonType: "date"}
        }
    }},
    // The three classes are disjoint parts of the games
    {$expr: {$lte: [{$add: ["$inaccuracies", "$mistakes", "$blunders"]}, "$games"]}}
]};
const result = db.createCollection(name, {validator, validationLevel: "strict", validationAction: "error",
                                          collation: {locale: "simple"}});
if (!result.ok) throw new Error(`Could not create ${name}: ${JSON.stringify(result)}`);
print(`Created ${name}. Run database/importer/build_move_quality.py to fill it.`);
