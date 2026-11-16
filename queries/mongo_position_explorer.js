function positionContinuations(positionKey) {
  return db.game_moves.aggregate([
    { $match: { "moves.position_before": positionKey } },
    { $unwind: "$moves" },
    { $match: { "moves.position_before": positionKey } },
    {
      $group: {
        _id: { gameId: "$_id", uci: "$moves.uci" },
        san: { $first: "$moves.san" }
      }
    },
    {
      $project: {
        _id: 0,
        gameId: "$_id.gameId",
        uci: "$_id.uci",
        san: 1
      }
    }
  ]);
}

const sampleId = process.env.CHESSMASTER_EXPLORER_GAME || "HlSQlhFo";
const ply = Number(process.env.CHESSMASTER_EXPLORER_PLY || "4");
const sample = db.game_moves.findOne({ _id: sampleId });
const move = sample?.moves[ply - 1];
if (!move) throw new Error(`Game ${sampleId} has no move at ply ${ply}`);
const positionKey = move.position_before;
const rows = positionContinuations(positionKey).toArray();

printjson({
  positionKey,
  gamesWithNextMove: new Set(rows.map(row => row.gameId)).size,
  sampleNextMoves: rows.filter(row => row.gameId === sampleId)
});

print(JSON.stringify(rows));