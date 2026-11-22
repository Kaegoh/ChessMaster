// Position filter: replace the single-field position index with (position_before, ply)
// The compound index serves every query the old one served, and position filters can bound the ply.
// The new index is built before the old one is dropped, so position lookups never lose their index.
const oldName = "position_before_lookup";
const newName = "position_ply_lookup";
const newKey = {"moves.position_before": 1, "moves.ply": 1};

if (db.getCollectionInfos({name: "game_moves"}).length === 0) {
    throw new Error("Apply 001_initial_collections.js first.");
}
const existing = db.game_moves.getIndexes();
const current = existing.find(index => index.name === newName);
if (current && JSON.stringify(current.key) !== JSON.stringify(newKey)) {
    throw new Error(`Index ${newName} exists with a different key. Review it before continuing.`);
}
if (!current) {
    db.game_moves.createIndex(newKey, {name: newName});
}
if (existing.some(index => index.name === oldName)) {
    db.game_moves.dropIndex(oldName);
}
printjson(db.game_moves.getIndexes().map(index => index.name));
