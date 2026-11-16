function fetchGameDetails(gameId) {
  const game = db.game_moves.findOne({ _id: gameId });
  if (!game) return null;

  const analysis = db.game_analysis.findOne({ _id: gameId });

  return {
    id: game._id,
    initialFen: game.initial_fen,
    moves: game.moves.map(move => move.san),
    originalPgn: game.original_pgn,
    hasAnalysis: analysis !== null,
    evaluations: analysis?.evaluations ?? [],
    moveCount: Math.ceil(game.moves.length / 2),
    lastMove: game.moves.at(-1)?.uci ?? null
  };
}

const details = fetchGameDetails("HlSQlhFo");
if (!details) throw new Error("Sample game HlSQlhFo is missing");
printjson(details);

const analysedGame = db.game_analysis.findOne({}, { _id: 1 });
if (!analysedGame) throw new Error("No analysed game found in the sample");

const analysedDetails = fetchGameDetails(analysedGame._id);
if (!analysedDetails?.hasAnalysis || analysedDetails.evaluations.length === 0) {
  throw new Error("Expected the game details to include evaluations");
}

printjson({
  id: analysedDetails.id,
  hasAnalysis: analysedDetails.hasAnalysis,
  evaluationCount: analysedDetails.evaluations.length
});

function fetchGameCardInputs(gameIds) {
  const cards = db.game_moves.aggregate([
    { $match: { _id: { $in: gameIds } } },
    {
      $project: {
        _id: 0,
        id: "$_id",
        initialFen: "$initial_fen",
        uciMoves: "$moves.uci",
        moveCount: { $ceil: { $divide: [{ $size: "$moves" }, 2] } },
        lastMove: { $ifNull: [{ $arrayElemAt: ["$moves.uci", -1] }, null] }
      }
    }
  ]).toArray();

  const byId = new Map(cards.map(card => [card.id, card]));
  return gameIds.map(id => byId.get(id) ?? null);
}

const cards = fetchGameCardInputs(["HlSQlhFo", "pqc7LhYX"]);
printjson(cards.map(card => card && {
  id: card.id,
  moveCount: card.moveCount,
  lastMove: card.lastMove
}));