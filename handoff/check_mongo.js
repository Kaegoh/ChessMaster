// Read only: reports which MongoDB migrations are applied and what data is loaded
// Run: mongosh "mongodb://localhost:27017/chessmaster" --quiet --file handoff/check_mongo.js
const has = (name) => db.getCollectionInfos({name}).length === 1;
const indexes = has("game_moves") ? db.game_moves.getIndexes().map((i) => i.name) : [];
const buckets = db.getCollectionInfos({name: "explorer_buckets"})[0];
// 004 changes the bucket cells from arrays (003) to objects
const schema = buckets && buckets.options.validator && buckets.options.validator.$jsonSchema;
const cells = schema && schema.oneOf && schema.oneOf[0].properties && schema.oneOf[0].properties.cells;
const keyed = !!(cells && cells.bsonType === "object");
const state = (ok) => (ok ? "applied" : "MISSING");
print(`Database: ${db.getName()}, server ${db.version()}`);
print(`001_initial_collections   ${state(has("game_moves") && has("game_analysis"))}`);
print(`002_position_ply_index    ${state(indexes.includes("position_ply_lookup") && !indexes.includes("position_before_lookup"))}`
    + (indexes.includes("position_before_lookup") ? "  (old index position_before_lookup still present)" : ""));
print(`003_explorer_buckets      ${state(!!buckets)}`);
print(`004_explorer_keyed_cells  ${state(keyed)}`);
print(`005_move_quality          ${state(has("move_quality"))}`);
// 006 changes the game_moves validator (schema_version 1 and 2) and adds two indexes
const movesInfo = db.getCollectionInfos({name: "game_moves"})[0];
const movesSchema = movesInfo && movesInfo.options.validator && movesInfo.options.validator.$and
    && movesInfo.options.validator.$and[0].$jsonSchema;
const endgames = !!(movesSchema && movesSchema.properties && movesSchema.properties.endgame)
    && indexes.includes("endgame_family_type") && indexes.includes("schema_v1_pending");
print(`006_endgame_types         ${state(endgames)}`);
if (has("game_moves")) {
    print(`game_moves documents:     ${db.game_moves.estimatedDocumentCount()}`);
    print(`game_analysis documents:  ${db.game_analysis.estimatedDocumentCount()}`);
    if (endgames) {
        // Both counts come from partial indexes, so no document is read
        const v1 = db.game_moves.countDocuments({schema_version: 1}, {hint: "schema_v1_pending"});
        const labelled = db.game_moves.countDocuments({"endgame.family": {$gte: ""}}, {hint: "endgame_family_type"});
        print(`game_moves schema:        ${v1} on version 1, ${db.game_moves.estimatedDocumentCount() - v1} on version 2`
            + ` (${labelled} with an endgame)`);
        print(`endgame backfill:         ${v1 === 0 ? "complete"
            : v1 + " documents still on version 1: run database/importer/backfill_endgames.py"}`);
    }
}
if (buckets) {
    const heads = db.explorer_buckets.countDocuments({"_id.b": "head"});
    const last = db.explorer_buckets.find({"_id.b": "head"}).sort({built_at: -1}).limit(1).toArray()[0];
    print(`explorer_buckets:         ${heads} precomputed positions`
        + (last ? `, built ${last.built_at.toISOString()}` : " (not built: run build_explorer.py)"));
}
if (has("move_quality")) {
    const rows = db.move_quality.estimatedDocumentCount();
    const newest = db.move_quality.find({}, {built_at: 1}).sort({built_at: -1}).limit(1).toArray()[0];
    print(`move_quality:             ${rows} (position, move) documents`
        + (newest ? `, built ${newest.built_at.toISOString()}` : " (not built: run build_move_quality.py)"));
}
