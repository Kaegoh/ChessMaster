function openingLineFilter(line) {
  const trimmed = line.trim();
  if (!trimmed) return {};

  return Object.fromEntries(
    trimmed.split(/\s+/).map((san, index) => [`moves.${index}.san`, san])
  );
}

const sampleId = "HlSQlhFo";
const line = "d4 d5 Nc3";
const filter = openingLineFilter(line);

printjson({
  line,
  matchCount: db.game_moves.countDocuments(filter),
  sampleMatches: db.game_moves.findOne({ _id: sampleId, ...filter }) !== null,
  sampleMatchesWrongOrder: db.game_moves.findOne({
    _id: sampleId,
    ...openingLineFilter("d4 Nc3 d5")
  }) !== null
});

function turnMoveFilter(moveNumber, color, san) {
  return {
    moves: {
      $elemMatch: { move_number: moveNumber, color, san }
    }
  };
}

const blackTurn3 = turnMoveFilter(3, "black", "Nf6");
const whiteTurn3 = turnMoveFilter(3, "white", "Nf6");

printjson({
  turn: "3... Nf6",
  matchCount: db.game_moves.countDocuments(blackTurn3),
  sampleMatches: db.game_moves.findOne({ _id: sampleId, ...blackTurn3 }) !== null,
  sampleMatchesWrongSide: db.game_moves.findOne({
    _id: sampleId,
    ...whiteTurn3
  }) !== null
});

function gamesByLength({ min, max, sort = "shortest", filter = {} } = {}) {
  const range = {};
  if (min !== undefined) range.$gte = min;
  if (max !== undefined) range.$lte = max;

  const pipeline = [
    { $match: filter },
    {
      $project: {
        moveCount: { $ceil: { $divide: [{ $size: "$moves" }, 2] } }
      }
    }
  ];

  if (Object.keys(range).length) {
    pipeline.push({ $match: { moveCount: range } });
  }

  pipeline.push(
    { $sort: { moveCount: sort === "longest" ? -1 : 1, _id: 1 } },
    { $limit: 5 }
  );

  return db.game_moves.aggregate(pipeline).toArray();
}

printjson({
  shortest: gamesByLength({ min: 18, max: 22 }),
  longest: gamesByLength({ min: 18, max: 22, sort: "longest" }),
  sampleAt19: gamesByLength({ min: 19, max: 19, filter: { _id: sampleId } }),
  sampleAt20: gamesByLength({ min: 20, max: 20, filter: { _id: sampleId } })
});

const combined = gamesByLength({
  min: 19,
  max: 19,
  filter: {
    ...openingLineFilter("d4 d5 Nc3"),
    ...turnMoveFilter(3, "black", "Nf6")
  }
});

printjson({ combined });